"""The single entry point for model calls (AGENTS.md: never call provider SDKs elsewhere).

``Gateway.complete_structured(task, schema, messages)`` -> validated Pydantic object.

* Nodes ask for a *task class*; the active profile decides the model.
* Structured-output ladder: json_schema -> tool_calling -> json_mode -> prompt_only, with
  validation-error feedback retries (max 2 repairs, PLAN §6).
* Response cache with replay (a miss in replay mode fails loudly, never goes live).
* Per-run token/$ ceiling, rate limiting, transient-error backoff, explicit context-window check.
* Fallback chains only when ``allow_fallbacks`` is on (opt-in: they change cost and privacy).
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from specwright.llm.cache import ResponseCache, request_key
from specwright.llm.cost import CallRecord, CostTracker, price_usd
from specwright.llm.profiles import CapabilityResolver, ModelCapabilities, ModelsConfig, is_local
from specwright.llm.ratelimit import RateLimiter
from specwright.llm.types import (
    LADDER,
    Backend,
    BackendError,
    BackendRequest,
    BudgetExceededError,
    ContextOverflowError,
    Message,
    RawCompletion,
    StructuredMode,
    StructuredOutputError,
    TransientBackendError,
    UnsupportedModeError,
)

T = TypeVar("T", bound=BaseModel)

MAX_REPAIRS = 2
MAX_TRANSIENT_RETRIES = 3
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def estimate_tokens(messages: list[Message]) -> int:
    """Conservative provider-agnostic estimate (over-counts slightly on purpose).

    A tokenizer-aware counter can be injected into :class:`Gateway` per model."""
    chars, images = 0, 0
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            chars += len(c)
        else:
            chars += sum(len(str(p.get("text", ""))) for p in c)
            images += sum(1 for p in c if p.get("type") == "image_url")
    return math.ceil(chars / 3.2) + 4 * len(messages) + 1500 * images  # ~1.5k tokens per image


def schema_prompt(schema: dict[str, Any]) -> str:
    return (
        "Respond with a single JSON object that conforms to this JSON Schema. "
        "No prose, no code fences.\n" + json.dumps(schema, sort_keys=True)
    )


def parse_json_object(text: str) -> Any:
    """Strip an optional code fence, then strict ``json.loads``. No free-form scraping."""
    m = _FENCE.match(text)
    return json.loads(m.group(1) if m else text)


class Gateway:
    def __init__(
        self,
        config: ModelsConfig,
        backend: Backend,
        cache: ResponseCache,
        tracker: CostTracker | None = None,
        *,
        profile: str | None = None,
        token_counter: Callable[[str, list[Message]], int] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        resolver: CapabilityResolver | None = None,
    ) -> None:
        self.config = config
        self.profile = config.profile(profile)
        self.profile_name = profile or config.active_profile
        self.backend = backend
        self.cache = cache
        self.tracker = tracker or CostTracker()
        self.resolver = resolver or CapabilityResolver(config)
        self._count = token_counter
        self._sleep, self._clock = sleep, clock
        self._limiters: dict[str, RateLimiter] = {}
        self._mode_idx: dict[str, int] = {}  # per-model ladder position, remembered across calls

    # ------------------------------------------------------------------ public API

    def model_for(self, task: str) -> str:
        return self.profile.model_for(task)

    def complete_structured(
        self,
        task: str,
        schema: type[T],
        messages: list[Message],
        *,
        prompt_id: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> T:
        primary = self.model_for(task)
        chain = [primary]
        if self.config.allow_fallbacks:
            chain += [m for m in self.profile.fallbacks if m != primary]
        last: BackendError | None = None
        for i, model in enumerate(chain):
            try:
                return self._complete_with(
                    model, task, schema, messages, prompt_id, max_tokens, temperature, i > 0
                )
            except (TransientBackendError, UnsupportedModeError) as exc:
                last = exc  # only provider failures fall through; validation errors do not
        assert last is not None
        raise last

    # ------------------------------------------------------------------ internals

    def _complete_with(
        self,
        model: str,
        task: str,
        schema: type[T],
        messages: list[Message],
        prompt_id: str | None,
        max_tokens: int | None,
        temperature: float,
        is_fallback: bool,
    ) -> T:
        caps = self.resolver.capabilities(model)
        json_schema = schema.model_json_schema()
        out_tokens = min(max_tokens or caps.max_output, caps.max_output)
        mode_idx = max(LADDER.index(caps.structured), self._mode_idx.get(model, 0))
        convo = list(messages)
        last_error = ""

        for attempt in range(1, MAX_REPAIRS + 2):
            while True:  # step down the ladder if the provider rejects a mode
                mode = LADDER[mode_idx]
                request = self._build_request(
                    model, caps, mode, convo, json_schema, schema.__name__, out_tokens, temperature
                )
                try:
                    raw, rec_index = self._call(request, task, prompt_id, attempt, is_fallback)
                    break
                except UnsupportedModeError:
                    if mode_idx + 1 >= len(LADDER):
                        raise
                    mode_idx += 1
                    self._mode_idx[model] = mode_idx

            try:
                parsed = schema.model_validate(parse_json_object(raw.text))
            except (ValidationError, ValueError) as exc:
                last_error = _short_error(exc)
                self._mark_invalid(rec_index)
                convo = [
                    *convo,
                    {"role": "assistant", "content": raw.text},
                    {
                        "role": "user",
                        "content": "Your reply failed validation:\n"
                        f"{last_error}\nReturn corrected JSON only.",
                    },
                ]
                continue
            return parsed
        raise StructuredOutputError(
            f"{task}: no valid {schema.__name__} after {MAX_REPAIRS} repairs: {last_error}"
        )

    def _build_request(
        self,
        model: str,
        caps: ModelCapabilities,
        mode: StructuredMode,
        convo: list[Message],
        json_schema: dict[str, Any],
        name: str,
        max_tokens: int,
        temperature: float,
    ) -> BackendRequest:
        msgs = list(convo)
        if mode in (StructuredMode.JSON_MODE, StructuredMode.PROMPT_ONLY):
            # these modes do not carry the schema natively: put it in the prompt
            last = msgs[-1]
            extra = "\n\n" + schema_prompt(json_schema)
            content = (
                last["content"] + extra
                if isinstance(last["content"], str)
                else [*last["content"], {"type": "text", "text": extra}]
            )
            msgs = [*msgs[:-1], {**last, "content": content}]
        need = (self._count(model, msgs) if self._count else estimate_tokens(msgs)) + max_tokens
        if mode in (StructuredMode.JSON_SCHEMA, StructuredMode.TOOL_CALLING):
            need += math.ceil(len(json.dumps(json_schema)) / 3.2)  # schema is sent natively
        limit = caps.effective_context
        if need > limit:
            raise ContextOverflowError(
                f"{model}: prompt+output needs ~{need} tokens but context is {limit}. "
                "Local models truncate silently, so Specwright fails instead."
            )
        local = is_local(model, caps.api_base)
        num_ctx = caps.num_ctx if (caps.num_ctx or local) else None
        if local and num_ctx is None:
            raise ContextOverflowError(
                f"{model}: local models need an explicit num_ctx in models.yaml"
            )
        return BackendRequest(
            model=model,
            messages=msgs,
            mode=mode,
            json_schema=json_schema if mode is not StructuredMode.PROMPT_ONLY else None,
            schema_name=name,
            temperature=temperature,
            max_tokens=max_tokens,
            num_ctx=num_ctx,
            api_base=caps.api_base,
        )

    def _limiter(self, model: str, caps_rpm: int | None) -> RateLimiter:
        key = model  # per model: free-tier RPM caps differ between models of one provider
        if key not in self._limiters:
            self._limiters[key] = RateLimiter(caps_rpm, clock=self._clock, sleep=self._sleep)
        return self._limiters[key]

    def _call(
        self, req: BackendRequest, task: str, prompt_id: str | None, attempt: int, fallback: bool
    ) -> tuple[RawCompletion, int]:
        key = request_key(req, task, prompt_id)
        t0 = self._clock()
        hit = self.cache.get(key)
        if hit is not None:
            idx = self._record(
                task,
                req.model,
                hit,
                0.0,
                True,
                attempt,
                fallback,
                cost=0.0,
                recorded=hit.cost_usd or 0.0,
            )
            return hit, idx
        if not self.cache.allows_live:
            raise self.cache.miss(key, task=task, prompt_id=prompt_id, model=req.model)

        self.tracker.check_budget()
        limiter = self._limiter(req.model, self.resolver.capabilities(req.model).rpm)
        raw = self._with_backoff(req, limiter)
        cost, unpriced = self._cost_of(req, raw)
        self.cache.put(
            key, replace(raw, cost_usd=cost, model=req.model), task=task, prompt_id=prompt_id
        )
        idx = self._record(
            task, req.model, raw, self._clock() - t0, False, attempt, fallback, cost=cost
        )
        if unpriced:
            # the call already happened: keep and cache its result, then stop the run
            raise BudgetExceededError(
                f"cannot enforce max_usd: no price for {req.model} (provider returned none). "
                "The response was recorded; add the model under `prices:` in models.yaml, "
                "or budget by max_tokens instead."
            )
        return raw, idx

    def _cost_of(self, req: BackendRequest, raw: RawCompletion) -> tuple[float, bool]:
        """``(usd, unpriced)``. Provider cost, else the models.yaml price table. A $ ceiling
        cannot be enforced for a paid model with no known price, so that is flagged (not read as
        $0); local models are free."""
        if raw.cost_usd is not None:
            return raw.cost_usd, False
        if req.model in self.config.prices:
            usd = price_usd(self.config.prices, req.model, raw.prompt_tokens, raw.completion_tokens)
            return usd, False
        unpriced = bool(self.tracker.budget.max_usd) and not is_local(req.model, req.api_base)
        return 0.0, unpriced

    def _with_backoff(self, req: BackendRequest, limiter: RateLimiter) -> RawCompletion:
        delay = 1.0
        for n in range(MAX_TRANSIENT_RETRIES + 1):
            limiter.acquire()
            try:
                return self.backend.complete(req)
            except TransientBackendError:
                if n == MAX_TRANSIENT_RETRIES:
                    raise
                self._sleep(delay)
                delay *= 2
        raise AssertionError("unreachable")  # pragma: no cover

    def _record(
        self,
        task: str,
        model: str,
        raw: RawCompletion,
        latency: float,
        cached: bool,
        attempt: int,
        fallback: bool,
        *,
        cost: float,
        recorded: float = 0.0,
    ) -> int:
        self.tracker.add(
            CallRecord(
                task=task,
                model=model,
                prompt_tokens=raw.prompt_tokens,
                completion_tokens=raw.completion_tokens,
                cost_usd=cost,
                latency_s=latency,
                cached=cached,
                attempt=attempt,
                valid=True,
                fallback=fallback,
                recorded_usd=recorded,
            )
        )
        return len(self.tracker.records) - 1

    def _mark_invalid(self, index: int) -> None:
        """Flag *this call's* record (by index, so a shared tracker cannot misattribute it)."""
        self.tracker.records[index] = replace(self.tracker.records[index], valid=False)


def _short_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}"
            for e in exc.errors()[:8]
        )
    return f"not valid JSON: {exc}"
