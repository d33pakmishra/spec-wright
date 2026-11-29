"""Replay-mode proof: a committed recording is served with no backend and no network.

If the prompt, schema or request shape changes, the recorded key changes and this test fails with
a CacheMissError. That is the CI behaviour PLAN §0A.9 asks for. Re-record deliberately with:
    uv run python tests/fixtures/record_probe_cache.py
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from specwright.llm.cache import CacheMode, ResponseCache
from specwright.llm.doctor import ProbeResult
from specwright.llm.gateway import Gateway
from specwright.llm.profiles import load_models_config
from specwright.llm.prompts import PromptStore
from specwright.llm.types import BackendRequest, CacheMissError, RawCompletion

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


class ExplodingBackend:
    def complete(self, request: BackendRequest) -> RawCompletion:
        raise AssertionError("replay mode must never reach a backend")


def _gateway(cache_dir: Path) -> Gateway:
    cfg = load_models_config(ROOT / "models.yaml")
    return Gateway(
        cfg, ExplodingBackend(), ResponseCache(cache_dir, CacheMode.REPLAY), profile="free"
    )


def test_committed_recording_replays_without_a_backend(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    shutil.copytree(ROOT / "tests" / "fixtures" / "llm_cache", cache)
    prompt = PromptStore(ROOT / "prompts").load("doctor_probe", 1)
    out = _gateway(cache).complete_structured(
        "cheap", ProbeResult, prompt.render({"n": "7"}), prompt_id=prompt.prompt_id, max_tokens=64
    )
    assert (out.status, out.echo) == ("ok", 7)


def test_changed_input_is_a_loud_miss_not_a_live_call(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    shutil.copytree(ROOT / "tests" / "fixtures" / "llm_cache", cache)
    prompt = PromptStore(ROOT / "prompts").load("doctor_probe", 1)
    with pytest.raises(CacheMissError, match="never called from replay mode"):
        _gateway(cache).complete_structured(
            "cheap",
            ProbeResult,
            prompt.render({"n": "8"}),
            prompt_id=prompt.prompt_id,
            max_tokens=64,
        )
