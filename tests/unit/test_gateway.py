"""Gateway behaviour against a scripted fake backend. No network, no provider SDKs."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest
from pydantic import BaseModel

from specwright.llm.cache import CacheMode, ResponseCache
from specwright.llm.cost import Budget, CostTracker
from specwright.llm.gateway import Gateway
from specwright.llm.profiles import ModelCapabilities, ModelsConfig, Profile
from specwright.llm.types import (
    BackendError,
    BackendRequest,
    BudgetExceededError,
    CacheMissError,
    ContextOverflowError,
    Message,
    RawCompletion,
    StructuredMode,
    StructuredOutputError,
    TransientBackendError,
    UnsupportedModeError,
)


class Answer(BaseModel):
    value: int


class FakeBackend:
    def __init__(self, script: Sequence[RawCompletion | Exception]) -> None:
        self.script = list(script)
        self.requests: list[BackendRequest] = []

    def complete(self, request: BackendRequest) -> RawCompletion:
        self.requests.append(request)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def ok(value: int = 1) -> RawCompletion:
    return RawCompletion(text=f'{{"value": {value}}}', prompt_tokens=100, completion_tokens=10)


def config(**over: object) -> ModelsConfig:
    base: dict[str, object] = {
        "active_profile": "p",
        "profiles": {
            "p": Profile(default="fake/main", cheap="fake/small", fallbacks=["fake/backup"])
        },
        "models": {
            "fake/main": ModelCapabilities(
                structured=StructuredMode.JSON_SCHEMA, context_window=8000
            ),
            "fake/small": ModelCapabilities(
                structured=StructuredMode.JSON_MODE, context_window=8000
            ),
            "fake/backup": ModelCapabilities(
                structured=StructuredMode.JSON_SCHEMA, context_window=8000
            ),
            "ollama/tiny": ModelCapabilities(
                structured=StructuredMode.JSON_SCHEMA,
                context_window=32000,
                num_ctx=1000,
                max_output=200,
            ),
            "ollama/noctx": ModelCapabilities(
                structured=StructuredMode.JSON_SCHEMA, context_window=32000
            ),
        },
        "prices": {"fake/main": {"input": 3.0, "output": 15.0}},
    }
    return ModelsConfig.model_validate({**base, **over})


def make(
    backend: FakeBackend,
    tmp_path: Path,
    mode: CacheMode = CacheMode.AUTO,
    cfg: ModelsConfig | None = None,
    budget: Budget | None = None,
) -> Gateway:
    return Gateway(
        cfg or config(),
        backend,
        ResponseCache(tmp_path / "cache", mode),
        CostTracker(budget or Budget()),
        sleep=lambda _s: None,
    )


MSGS: list[Message] = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]


def test_returns_validated_model_and_tracks_cost(tmp_path: Path) -> None:
    gw = make(FakeBackend([ok(7)]), tmp_path)
    assert gw.complete_structured("generate", Answer, MSGS, prompt_id="n/v1").value == 7
    rec = gw.tracker.records[0]
    assert rec.model == "fake/main"
    assert rec.cost_usd == pytest.approx((100 * 3.0 + 10 * 15.0) / 1e6)  # config price table
    assert gw.tracker.summary()["first_try_schema_validity"] == 1.0


def test_task_class_routes_to_model(tmp_path: Path) -> None:
    be = FakeBackend([ok()])
    make(be, tmp_path).complete_structured("cheap", Answer, MSGS)
    assert be.requests[0].model == "fake/small"
    assert be.requests[0].mode is StructuredMode.JSON_MODE


def test_json_mode_puts_schema_in_prompt_but_json_schema_mode_does_not(tmp_path: Path) -> None:
    be = FakeBackend([ok(), ok()])
    gw = make(be, tmp_path, CacheMode.OFF)
    gw.complete_structured("cheap", Answer, MSGS)
    gw.complete_structured("generate", Answer, MSGS)
    assert "JSON Schema" in be.requests[0].messages[-1]["content"]
    assert "JSON Schema" not in be.requests[1].messages[-1]["content"]
    assert be.requests[1].json_schema is not None


def test_cache_hit_avoids_backend_and_costs_nothing(tmp_path: Path) -> None:
    be = FakeBackend([ok(3)])
    gw = make(be, tmp_path)
    gw.complete_structured("generate", Answer, MSGS, prompt_id="n/v1")
    gw.complete_structured("generate", Answer, MSGS, prompt_id="n/v1")
    assert len(be.requests) == 1
    assert [r.cached for r in gw.tracker.records] == [False, True]
    assert gw.tracker.records[1].cost_usd == 0.0


def test_replay_mode_miss_fails_loudly_and_never_calls_backend(tmp_path: Path) -> None:
    be = FakeBackend([ok()])
    gw = make(be, tmp_path, CacheMode.REPLAY)
    with pytest.raises(CacheMissError, match="replay mode"):
        gw.complete_structured("generate", Answer, MSGS, prompt_id="n/v1")
    assert be.requests == []


def test_replay_reproduces_a_recorded_run(tmp_path: Path) -> None:
    make(FakeBackend([ok(9)]), tmp_path, CacheMode.RECORD).complete_structured(
        "generate", Answer, MSGS, prompt_id="n/v1"
    )
    replayed = make(FakeBackend([]), tmp_path, CacheMode.REPLAY)
    assert replayed.complete_structured("generate", Answer, MSGS, prompt_id="n/v1").value == 9


def test_changed_prompt_changes_cache_key(tmp_path: Path) -> None:
    be = FakeBackend([ok(1), ok(2)])
    gw = make(be, tmp_path)
    gw.complete_structured("generate", Answer, MSGS, prompt_id="n/v1")
    other: list[Message] = [*MSGS[:-1], {"role": "user", "content": "different"}]
    assert gw.complete_structured("generate", Answer, other, prompt_id="n/v1").value == 2


def test_repair_retry_feeds_back_validation_error_then_succeeds(tmp_path: Path) -> None:
    bad = RawCompletion(text='{"value": "nope"}', prompt_tokens=10, completion_tokens=5)
    be = FakeBackend([bad, ok(4)])
    gw = make(be, tmp_path)
    assert gw.complete_structured("generate", Answer, MSGS).value == 4
    feedback = be.requests[1].messages[-1]["content"]
    assert "failed validation" in feedback
    assert "value" in feedback
    s = gw.tracker.summary()
    assert s["retry_rate"] == 0.5
    assert s["first_try_schema_validity"] == 0.0


def test_gives_up_after_two_repairs(tmp_path: Path) -> None:
    bad = RawCompletion(text="not json at all")
    gw = make(FakeBackend([bad, bad, bad]), tmp_path)
    with pytest.raises(StructuredOutputError, match="after 2 repairs"):
        gw.complete_structured("generate", Answer, MSGS)


def test_code_fence_is_stripped_but_prose_is_not_scraped(tmp_path: Path) -> None:
    fenced = RawCompletion(text='```json\n{"value": 5}\n```')
    assert (
        make(FakeBackend([fenced]), tmp_path).complete_structured("generate", Answer, MSGS).value
        == 5
    )
    chatty = RawCompletion(text='Sure! {"value": 5}')
    with pytest.raises(StructuredOutputError):
        make(FakeBackend([chatty] * 3), tmp_path / "b").complete_structured(
            "generate", Answer, MSGS
        )


def test_ladder_steps_down_when_mode_unsupported(tmp_path: Path) -> None:
    be = FakeBackend([UnsupportedModeError("no json_schema"), ok(2)])
    gw = make(be, tmp_path)
    assert gw.complete_structured("generate", Answer, MSGS).value == 2
    assert [r.mode for r in be.requests] == [
        StructuredMode.JSON_SCHEMA,
        StructuredMode.TOOL_CALLING,
    ]


def test_transient_errors_back_off_then_succeed(tmp_path: Path) -> None:
    sleeps: list[float] = []
    be = FakeBackend([TransientBackendError("429"), TransientBackendError("429"), ok()])
    gw = Gateway(config(), be, ResponseCache(tmp_path, CacheMode.OFF), sleep=sleeps.append)
    gw.complete_structured("generate", Answer, MSGS)
    assert sleeps == [1.0, 2.0]


def test_budget_ceiling_stops_before_the_next_live_call(tmp_path: Path) -> None:
    be = FakeBackend([ok(), ok()])
    gw = make(be, tmp_path, CacheMode.OFF, budget=Budget(max_tokens=100))
    gw.complete_structured("generate", Answer, MSGS)  # spends 110 tokens
    with pytest.raises(BudgetExceededError):
        gw.complete_structured("generate", Answer, MSGS)
    assert len(be.requests) == 1


def test_fallbacks_are_opt_in(tmp_path: Path) -> None:
    fail = TransientBackendError("down")
    default = make(FakeBackend([fail] * 4), tmp_path)
    with pytest.raises(TransientBackendError):
        default.complete_structured("generate", Answer, MSGS)

    be = FakeBackend([fail] * 4 + [ok(8)])
    gw = make(be, tmp_path / "fb", CacheMode.OFF, cfg=config(allow_fallbacks=True))
    assert gw.complete_structured("generate", Answer, MSGS).value == 8
    assert be.requests[-1].model == "fake/backup"
    assert gw.tracker.records[-1].fallback is True


def test_non_provider_errors_do_not_trigger_fallback(tmp_path: Path) -> None:
    be = FakeBackend([BackendError("auth")])
    gw = make(be, tmp_path, cfg=config(allow_fallbacks=True))
    with pytest.raises(BackendError):
        gw.complete_structured("generate", Answer, MSGS)
    assert len(be.requests) == 1


def test_context_overflow_fails_instead_of_truncating(tmp_path: Path) -> None:
    cfg = config(profiles={"p": Profile(default="ollama/tiny")})
    gw = make(FakeBackend([]), tmp_path, cfg=cfg)
    huge: list[Message] = [{"role": "user", "content": "x" * 5000}]
    with pytest.raises(ContextOverflowError, match="Local models truncate silently"):
        gw.complete_structured("generate", Answer, huge)


def test_local_models_must_declare_num_ctx(tmp_path: Path) -> None:
    cfg = config(profiles={"p": Profile(default="ollama/noctx")})
    with pytest.raises(ContextOverflowError, match="explicit num_ctx"):
        make(FakeBackend([]), tmp_path, cfg=cfg).complete_structured("generate", Answer, MSGS)


def test_local_request_carries_num_ctx(tmp_path: Path) -> None:
    cfg = config(profiles={"p": Profile(default="ollama/tiny")})
    be = FakeBackend([ok()])
    make(be, tmp_path, cfg=cfg).complete_structured("generate", Answer, MSGS)
    assert be.requests[0].num_ctx == 1000


def test_trace_is_written_as_jsonl(tmp_path: Path) -> None:
    trace = tmp_path / "t" / "trace.jsonl"
    gw = make(FakeBackend([ok()]), tmp_path)
    gw.tracker.trace_path = trace
    gw.complete_structured("generate", Answer, MSGS)
    assert len(trace.read_text().splitlines()) == 1


def test_usd_budget_cannot_be_enforced_for_an_unpriced_paid_model(tmp_path: Path) -> None:
    """Before: five live calls ran under max_usd=0.0001 because unknown price read as $0."""
    cfg = config(profiles={"p": Profile(default="fake/unpriced")})
    gw = make(FakeBackend([ok()]), tmp_path, CacheMode.OFF, cfg=cfg, budget=Budget(max_usd=0.0001))
    with pytest.raises(BudgetExceededError, match="no price for fake/unpriced"):
        gw.complete_structured("generate", Answer, MSGS)
    assert len(gw.tracker.records) == 1  # the paid call is accounted for, not lost


def test_usd_budget_allows_local_models_and_priced_models(tmp_path: Path) -> None:
    cfg = config(profiles={"p": Profile(default="ollama/tiny")})
    gw = make(FakeBackend([ok()]), tmp_path, CacheMode.OFF, cfg=cfg, budget=Budget(max_usd=1.0))
    gw.complete_structured("generate", Answer, MSGS)  # local = free, no price needed
    gw2 = make(FakeBackend([ok()]), tmp_path, CacheMode.OFF, budget=Budget(max_usd=1.0))
    gw2.complete_structured("generate", Answer, MSGS)  # fake/main has a price


def test_replay_reports_what_the_recording_cost(tmp_path: Path) -> None:
    rec = make(FakeBackend([ok()]), tmp_path, CacheMode.RECORD)
    rec.complete_structured("generate", Answer, MSGS, prompt_id="n/v1")
    spent = rec.tracker.summary()["usd"]
    assert spent > 0
    rep = make(FakeBackend([]), tmp_path, CacheMode.REPLAY)
    rep.complete_structured("generate", Answer, MSGS, prompt_id="n/v1")
    s = rep.tracker.summary()
    assert s["live_usd"] == 0.0
    assert s["recorded_usd"] == pytest.approx(spent)  # Phase 3's "$ per feature" comes from here


def test_ladder_step_down_is_remembered_across_calls(tmp_path: Path) -> None:
    be = FakeBackend([UnsupportedModeError("no schema"), ok(1), ok(2)])
    gw = make(be, tmp_path, CacheMode.OFF)
    gw.complete_structured("generate", Answer, MSGS)
    gw.complete_structured("generate", Answer, MSGS)
    assert [r.mode for r in be.requests] == [
        StructuredMode.JSON_SCHEMA,
        StructuredMode.TOOL_CALLING,
        StructuredMode.TOOL_CALLING,  # not re-trying the rejected json_schema mode
    ]


def test_invalid_flag_lands_on_this_calls_record_even_with_interleaved_records(
    tmp_path: Path,
) -> None:
    bad = RawCompletion(text="nope", prompt_tokens=1, completion_tokens=1)
    gw = make(FakeBackend([bad, ok()]), tmp_path, CacheMode.OFF)
    gw.complete_structured("generate", Answer, MSGS)
    assert [r.valid for r in gw.tracker.records] == [False, True]
    assert [r.attempt for r in gw.tracker.records] == [1, 2]


def test_token_estimate_counts_the_schema_for_native_modes(tmp_path: Path) -> None:
    class Big(BaseModel):
        value: int = 0
        notes: str = "x" * 6000  # default text lives in the JSON schema

    cfg = config(profiles={"p": Profile(default="ollama/tiny")})  # num_ctx 1000
    with pytest.raises(ContextOverflowError):
        make(FakeBackend([]), tmp_path, cfg=cfg).complete_structured("generate", Big, MSGS)


def test_unpriced_paid_response_is_cached_before_the_run_stops(tmp_path: Path) -> None:
    """Review #2: the budget error used to fire before cache/record, losing a paid response."""
    cfg = config(profiles={"p": Profile(default="fake/unpriced")})
    be = FakeBackend([ok(5)])
    gw = make(be, tmp_path, CacheMode.AUTO, cfg=cfg, budget=Budget(max_usd=1.0))
    with pytest.raises(BudgetExceededError):
        gw.complete_structured("generate", Answer, MSGS, prompt_id="n/v1")
    assert list((tmp_path / "cache").rglob("*.json")), "paid response must be written to the cache"
    again = make(FakeBackend([]), tmp_path, CacheMode.REPLAY, cfg=cfg)
    assert again.complete_structured("generate", Answer, MSGS, prompt_id="n/v1").value == 5
