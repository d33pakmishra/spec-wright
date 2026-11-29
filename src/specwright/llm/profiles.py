"""Model profiles and capability detection (PLAN §3A.2-3A.3). Provider choice is config only."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from specwright.llm.types import TASK_CLASSES, StructuredMode

FALLBACK_EMBED_MODEL = "fastembed/BAAI/bge-small-en-v1.5"
LOCAL_PREFIXES = ("ollama", "ollama_chat", "vllm", "lm_studio", "llamafile", "hosted_vllm")


OPTIONAL_TASKS = frozenset({"judge", "vision"})


class TaskNotConfiguredError(KeyError):
    """An optional task class (judge, vision) has no model in this profile. For vision the image
    pipeline falls back to OCR-only; the judge is simply unavailable (PLAN §3A.3, §0A.2)."""

    def __init__(self, task: str) -> None:
        super().__init__(f"no model configured for optional task {task!r} in this profile")
        self.task = task


class ModelCapabilities(BaseModel):
    """What a model can do. Seeded from LiteLLM, overridden in models.yaml, verified by doctor."""

    model_config = ConfigDict(extra="forbid")

    structured: StructuredMode = StructuredMode.JSON_MODE
    vision: bool = False
    context_window: int = 8192
    max_output: int = 4096
    num_ctx: int | None = Field(
        default=None, description="Explicit context for local servers; prompts above it fail."
    )
    rpm: int | None = None
    rpd: int | None = None
    concurrency: int = 4
    api_base: str | None = None

    @property
    def effective_context(self) -> int:
        return min(self.num_ctx, self.context_window) if self.num_ctx else self.context_window


class Profile(BaseModel):
    """``default`` plus per-task overrides. Flat on purpose so YAML stays readable."""

    model_config = ConfigDict(extra="forbid")

    default: str
    extract: str | None = None
    generate: str | None = None
    vision: str | None = None
    critic: str | None = None
    judge: str | None = None
    cheap: str | None = None
    embed: str | None = None
    fallbacks: list[str] = Field(default_factory=list)  # used only if allow_fallbacks is true

    def model_for(self, task: str) -> str:
        if task not in TASK_CLASSES:
            raise KeyError(f"unknown task class {task!r}")
        if task == "embed":
            return self.embed or FALLBACK_EMBED_MODEL
        configured = getattr(self, task)
        if task in OPTIONAL_TASKS:
            # never silently reuse the generator as judge (circular, PLAN §0A.2) or a text-only
            # default as the vision model: degrade explicitly instead
            if not configured:
                raise TaskNotConfiguredError(task)
            return str(configured)
        return str(configured or self.default)


class Price(BaseModel):
    """USD per 1M tokens; used when the provider response carries no cost."""

    model_config = ConfigDict(extra="forbid")

    input: float
    output: float


class ModelsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_profile: str
    profiles: dict[str, Profile]
    models: dict[str, ModelCapabilities] = Field(default_factory=dict)
    prices: dict[str, Price] = Field(default_factory=dict)
    allow_fallbacks: bool = Field(
        default=False, description="Opt-in only: silent escalation changes cost and privacy."
    )

    def profile(self, name: str | None = None) -> Profile:
        key = name or self.active_profile
        if key not in self.profiles:
            raise KeyError(f"unknown profile {key!r}; known: {sorted(self.profiles)}")
        return self.profiles[key]


def load_models_config(path: Path) -> ModelsConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ModelsConfig.model_validate(data)


def provider_of(model: str) -> str:
    return model.split("/", 1)[0] if "/" in model else "openai"


def is_local(model: str, api_base: str | None = None) -> bool:
    """Local server: by provider prefix, or any model pointed at a loopback/LAN ``api_base``
    (llama.cpp / LM Studio are often addressed as ``openai/...``)."""
    if provider_of(model) in LOCAL_PREFIXES:
        return True
    if api_base:
        host = api_base.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
        return host in {"localhost", "127.0.0.1", "0.0.0.0", "::1", "host.docker.internal"}  # noqa: S104
    return False


LiteLLMInfo = Callable[[str], Mapping[str, Any] | None]


def _litellm_info(model: str) -> Mapping[str, Any] | None:  # pragma: no cover - needs litellm data
    try:
        # use the cost map bundled with the package: never fetch it from GitHub (AGENTS: no
        # network in tests; also makes capability data reproducible)
        os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
        import litellm

        litellm.suppress_debug_info = True  # it prints 'Provider List' noise for unknown models
        info = litellm.get_model_info(model)
        return dict(info)
    except Exception:
        return None


class CapabilityResolver:
    """models.yaml override > LiteLLM model info > conservative default."""

    def __init__(self, config: ModelsConfig, litellm_info: LiteLLMInfo | None = None) -> None:
        self._config = config
        self._info = litellm_info if litellm_info is not None else _litellm_info

    def capabilities(self, model: str) -> ModelCapabilities:
        if model in self._config.models:
            return self._config.models[model]
        info = self._info(model)
        if not info:
            return ModelCapabilities(num_ctx=None)
        return ModelCapabilities(
            structured=(
                StructuredMode.JSON_SCHEMA
                if info.get("supports_response_schema")
                else StructuredMode.TOOL_CALLING
                if info.get("supports_function_calling")
                else StructuredMode.JSON_MODE
            ),
            vision=bool(info.get("supports_vision")),
            context_window=int(info.get("max_input_tokens") or 8192),
            max_output=int(info.get("max_output_tokens") or 4096),
        )
