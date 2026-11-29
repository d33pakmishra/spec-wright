"""Response cache keyed by request hash. CI replays it, so a miss must fail loudly (§0A.9)."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from specwright.llm.types import BackendRequest, CacheMissError, RawCompletion


class CacheMode(StrEnum):
    AUTO = "auto"  # read hits, call live on a miss, store the result
    REPLAY = "replay"  # read hits, a miss raises CacheMissError. Never goes live.
    RECORD = "record"  # always call live and overwrite
    OFF = "off"  # no cache at all

    @classmethod
    def from_env(cls, default: CacheMode | None = None) -> CacheMode:
        raw = os.environ.get("SPECWRIGHT_LLM_CACHE_MODE")
        return cls(raw) if raw else (default or cls.AUTO)


def _stable_messages(messages: list[Any]) -> list[Any]:
    """Image data URIs are replaced by their digest: same image, same key, small key payload."""
    out: list[Any] = []
    for m in messages:
        c = m["content"]
        if isinstance(c, list):
            parts = []
            for p in c:
                url = p.get("image_url", {}).get("url", "") if p.get("type") == "image_url" else ""
                if url.startswith("data:"):
                    p = {"type": "image_url", "sha256": hashlib.sha256(url.encode()).hexdigest()}
                parts.append(p)
            m = {**m, "content": parts}
        out.append(m)
    return out


def request_key(req: BackendRequest, task: str, prompt_id: str | None) -> str:
    """Hash of everything that determines a response. The structured-output *mode* is excluded
    on purpose, so replay still works if the ladder resolves differently on another machine."""
    payload: dict[str, Any] = {
        "v": 1,
        "task": task,
        "prompt": prompt_id,
        "model": req.model,
        "messages": _stable_messages(req.messages),
        "schema": req.json_schema,
        "temperature": req.temperature,
        "max_tokens": req.max_tokens,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass
class ResponseCache:
    root: Path
    mode: CacheMode = CacheMode.AUTO

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    @property
    def reads(self) -> bool:
        return self.mode in (CacheMode.AUTO, CacheMode.REPLAY)

    @property
    def writes(self) -> bool:
        return self.mode in (CacheMode.AUTO, CacheMode.RECORD)

    @property
    def allows_live(self) -> bool:
        return self.mode is not CacheMode.REPLAY

    def get(self, key: str) -> RawCompletion | None:
        if not self.reads:
            return None
        path = self._path(key)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return RawCompletion(
            text=data["text"],
            prompt_tokens=data.get("prompt_tokens", 0),
            completion_tokens=data.get("completion_tokens", 0),
            cost_usd=data.get("cost_usd"),
            model=data.get("model", ""),
        )

    def miss(self, key: str, *, task: str, prompt_id: str | None, model: str) -> CacheMissError:
        return CacheMissError(
            f"LLM cache miss in replay mode (task={task}, model={model}, prompt={prompt_id}, "
            f"key={key[:12]}). A prompt/schema/input change invalidates recorded responses: "
            "re-record with SPECWRIGHT_LLM_CACHE_MODE=record and commit the cache. "
            "Live models are never called from replay mode."
        )

    def put(self, key: str, completion: RawCompletion, *, task: str, prompt_id: str | None) -> None:
        if not self.writes:
            return
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        body = {
            "task": task,
            "prompt": prompt_id,
            "model": completion.model,
            "text": completion.text,
            "prompt_tokens": completion.prompt_tokens,
            "completion_tokens": completion.completion_tokens,
            "cost_usd": completion.cost_usd,
        }
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(body, fh, indent=1, sort_keys=True, ensure_ascii=False)
            os.replace(tmp, path)  # atomic: never leave a half-written entry
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
