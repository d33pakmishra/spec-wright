"""``specwright doctor``: keys, models, capabilities, and an optional live probe."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from specwright.llm.gateway import Gateway
from specwright.llm.profiles import (
    CapabilityResolver,
    ModelsConfig,
    TaskNotConfiguredError,
    is_local,
    provider_of,
)
from specwright.llm.prompts import PromptStore
from specwright.llm.types import TASK_CLASSES

KEY_ENV = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "cerebras": "CEREBRAS_API_KEY",
    "together_ai": "TOGETHERAI_API_KEY",
    "fireworks_ai": "FIREWORKS_AI_API_KEY",
}
NOT_CONFIGURED = "(not configured)"
LOCAL_OR_AMBIENT = {"fastembed", "azure", "bedrock", "vertex_ai"}


class ProbeResult(BaseModel):
    status: Literal["ok"]
    echo: int


@dataclass(frozen=True)
class DoctorRow:
    task: str
    model: str
    key: str  # "ok" | "MISSING <ENV>" | "local" | "ambient"
    structured: str
    vision: bool
    context: int
    num_ctx_ok: bool
    probe: str = ""


def key_status(model: str, env: Mapping[str, str]) -> str:
    prov = provider_of(model)
    if is_local(model) or prov in LOCAL_OR_AMBIENT:
        return "local" if is_local(model) or prov == "fastembed" else "ambient"
    var = KEY_ENV.get(prov)
    if var is None:
        return "unknown provider"
    return "ok" if env.get(var) else f"MISSING {var}"


def build_report(
    config: ModelsConfig, profile: str | None = None, env: Mapping[str, str] | None = None
) -> list[DoctorRow]:
    env = os.environ if env is None else env
    resolver = CapabilityResolver(config)
    prof = config.profile(profile)
    rows: list[DoctorRow] = []
    for task in TASK_CLASSES:
        try:
            model = prof.model_for(task)
        except TaskNotConfiguredError:
            rows.append(DoctorRow(task, NOT_CONFIGURED, "n/a", "-", False, 0, True))
            continue
        caps = resolver.capabilities(model)
        rows.append(
            DoctorRow(
                task=task,
                model=model,
                key=key_status(model, env),
                structured=caps.structured.value,
                vision=caps.vision,
                context=caps.effective_context,
                num_ctx_ok=(not is_local(model)) or caps.num_ctx is not None,
            )
        )
    return rows


def warnings(rows: list[DoctorRow]) -> list[str]:
    """Config smells that silently undermine eval validity (PLAN §0A.2, §3A.2)."""
    by_task = {r.task: r for r in rows}
    out: list[str] = []
    gen, judge, vision = by_task["generate"], by_task["judge"], by_task["vision"]
    if vision.model == NOT_CONFIGURED:
        out.append("no vision model: images fall back to OCR-only with low confidence (§3A.3)")
    if judge.model == NOT_CONFIGURED:
        out.append(
            "no judge configured: judged metrics are unavailable (never reuse the generator)"
        )
    elif gen.model == judge.model:
        out.append(
            f"judge and generate share {gen.model}: eval scores will be circular. "
            "Set a judge from a different family before reporting results."
        )
    elif judge.model in {r.model for r in rows if r.task != "judge"}:
        clash = sorted(r.task for r in rows if r.task != "judge" and r.model == judge.model)
        out.append(
            f"judge {judge.model} is also used for {', '.join(clash)}: the pipeline must never "
            "call the model that judges it (§0A.2)"
        )
    elif provider_of(gen.model) == provider_of(judge.model):
        out.append(
            f"judge and generate are both {provider_of(gen.model)}: prefer a different family"
        )
    return out


def probe(gateway: Gateway, rows: list[DoctorRow], prompts: PromptStore) -> list[DoctorRow]:
    """One tiny JSON-schema call per distinct model (live; bypasses nothing, uses the cache mode
    the gateway was built with). ``embed`` and rows with missing keys are skipped."""
    prompt = prompts.load("doctor_probe", 1)
    seen: dict[str, str] = {}
    out: list[DoctorRow] = []
    for row in rows:
        if (
            row.task == "embed"
            or row.model == NOT_CONFIGURED
            or row.key.startswith(("MISSING", "unknown"))
            or not row.num_ctx_ok
        ):
            out.append(_with(row, "skipped"))
            continue
        if row.model not in seen:
            try:
                res = gateway.complete_structured(
                    row.task,
                    ProbeResult,
                    prompt.render({"n": "7"}),
                    prompt_id=prompt.prompt_id,
                    max_tokens=64,
                )
                seen[row.model] = "ok" if res.echo == 7 else "wrong echo"
            except Exception as exc:
                seen[row.model] = f"FAIL {type(exc).__name__}: {str(exc)[:60]}"
        out.append(_with(row, seen[row.model]))
    return out


def _with(row: DoctorRow, probe_result: str) -> DoctorRow:
    return DoctorRow(**{**row.__dict__, "probe": probe_result})
