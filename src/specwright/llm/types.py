"""Shared LLM-layer types. Provider SDKs are never imported here."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal, Protocol, TypedDict

TaskClass = Literal["extract", "generate", "vision", "critic", "judge", "cheap", "embed"]
TASK_CLASSES: tuple[str, ...] = (
    "extract",
    "generate",
    "vision",
    "critic",
    "judge",
    "cheap",
    "embed",
)


ContentPart = dict[
    str, Any
]  # {"type": "text", "text": ...} | {"type": "image_url", "image_url": {"url": ...}}


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str | list[ContentPart]  # a list of parts carries images (vision task)


def image_part(data: bytes, mime: str = "image/png") -> ContentPart:
    import base64

    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"},
    }


def text_of(content: str | list[ContentPart]) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(str(p.get("text", "")) for p in content if p.get("type") == "text")


class StructuredMode(StrEnum):
    """Structured-output ladder, best first (PLAN §3A.3). Constrained decoding for local models
    (Ollama ``format=<schema>``, vLLM guided decoding) is reached through ``JSON_SCHEMA``."""

    JSON_SCHEMA = "json_schema"
    TOOL_CALLING = "tool_calling"
    JSON_MODE = "json_mode"
    PROMPT_ONLY = "prompt_only"


LADDER: tuple[StructuredMode, ...] = (
    StructuredMode.JSON_SCHEMA,
    StructuredMode.TOOL_CALLING,
    StructuredMode.JSON_MODE,
    StructuredMode.PROMPT_ONLY,
)


class LLMError(Exception):
    """Base class for gateway errors."""


class CacheMissError(LLMError):
    """Replay mode saw a request that was never recorded. CI must fail loudly here."""


class BudgetExceededError(LLMError):
    """The per-run token/$ ceiling was reached."""


class ContextOverflowError(LLMError):
    """The prompt (plus reserved output) does not fit the model's configured context."""


class StructuredOutputError(LLMError):
    """The model never produced output that validates against the schema."""


class BackendError(LLMError):
    """A provider call failed (non-retryable)."""


class TransientBackendError(BackendError):
    """Rate limit / timeout / 5xx: safe to retry with backoff."""


class UnsupportedModeError(BackendError):
    """The model/provider rejected the requested structured-output mode: step down the ladder."""


@dataclass(frozen=True)
class BackendRequest:
    model: str
    messages: list[Message]
    mode: StructuredMode
    json_schema: dict[str, Any] | None
    schema_name: str = "response"
    temperature: float = 0.0
    max_tokens: int = 4096
    num_ctx: int | None = None
    timeout_s: float = 120.0
    api_base: str | None = None


@dataclass(frozen=True)
class RawCompletion:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float | None = None
    model: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class Backend(Protocol):
    """One provider-call implementation. The only production one wraps LiteLLM."""

    def complete(self, request: BackendRequest) -> RawCompletion: ...
