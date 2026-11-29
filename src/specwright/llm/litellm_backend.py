"""The one place that touches a provider SDK (via LiteLLM). Imported lazily so that replaying
a cache, running tests and ``specwright doctor`` without ``--probe`` never load it."""

from __future__ import annotations

import re
from typing import Any

from specwright.llm.types import (
    BackendError,
    BackendRequest,
    RawCompletion,
    StructuredMode,
    TransientBackendError,
    UnsupportedModeError,
)

_TOOL_NAME = "emit"
_MODE_HINT = re.compile(
    r"response_format|json_schema|json_object|tool|function|schema|structured", re.IGNORECASE
)


def build_litellm_kwargs(req: BackendRequest) -> dict[str, Any]:
    """Pure translation of a BackendRequest to ``litellm.completion`` kwargs (unit-tested)."""
    kw: dict[str, Any] = {
        "model": req.model,
        "messages": req.messages,
        "temperature": req.temperature,
        "max_tokens": req.max_tokens,
        "timeout": req.timeout_s,
    }
    if req.api_base:
        kw["api_base"] = req.api_base
    if req.num_ctx is not None:
        kw["num_ctx"] = req.num_ctx  # Ollama truncates silently otherwise
    if req.mode is StructuredMode.JSON_SCHEMA and req.json_schema is not None:
        kw["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": req.schema_name, "schema": req.json_schema, "strict": False},
        }
    elif req.mode is StructuredMode.TOOL_CALLING and req.json_schema is not None:
        kw["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": _TOOL_NAME,
                    "description": "Return the final structured answer.",
                    "parameters": req.json_schema,
                },
            }
        ]
        kw["tool_choice"] = {"type": "function", "function": {"name": _TOOL_NAME}}
    elif req.mode is StructuredMode.JSON_MODE:
        kw["response_format"] = {"type": "json_object"}
    return kw


class LiteLLMBackend:
    def complete(self, request: BackendRequest) -> RawCompletion:  # pragma: no cover - live only
        import litellm
        import litellm.exceptions as lex

        try:
            resp = litellm.completion(**build_litellm_kwargs(request))
        except (lex.RateLimitError, lex.Timeout, lex.ServiceUnavailableError) as exc:
            raise TransientBackendError(str(exc)) from exc
        except (lex.UnsupportedParamsError, lex.BadRequestError) as exc:
            if request.mode is not StructuredMode.PROMPT_ONLY and _MODE_HINT.search(str(exc)):
                raise UnsupportedModeError(str(exc)) from exc
            raise BackendError(str(exc)) from exc
        except lex.APIConnectionError as exc:
            raise TransientBackendError(str(exc)) from exc
        except Exception as exc:
            raise BackendError(f"{type(exc).__name__}: {exc}") from exc

        msg = resp.choices[0].message
        text = msg.content or ""
        if request.mode is StructuredMode.TOOL_CALLING and getattr(msg, "tool_calls", None):
            text = msg.tool_calls[0].function.arguments
        usage = getattr(resp, "usage", None)
        try:
            cost: float | None = float(litellm.completion_cost(completion_response=resp))
        except Exception:
            cost = None
        return RawCompletion(
            text=text,
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            cost_usd=cost,
            model=request.model,
        )
