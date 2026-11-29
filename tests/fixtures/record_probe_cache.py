"""Re-record tests/fixtures/llm_cache for the replay integration test (uses a scripted backend,
not a live model, so it is deterministic and free)."""

from __future__ import annotations

import shutil
from pathlib import Path

from specwright.llm.cache import CacheMode, ResponseCache
from specwright.llm.doctor import ProbeResult
from specwright.llm.gateway import Gateway
from specwright.llm.profiles import load_models_config
from specwright.llm.prompts import PromptStore
from specwright.llm.types import BackendRequest, RawCompletion

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "tests" / "fixtures" / "llm_cache"


class Scripted:
    def complete(self, request: BackendRequest) -> RawCompletion:
        return RawCompletion(
            text='{"status": "ok", "echo": 7}',
            prompt_tokens=60,
            completion_tokens=8,
            cost_usd=0.0001,
        )


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    cfg = load_models_config(ROOT / "models.yaml")
    gw = Gateway(cfg, Scripted(), ResponseCache(OUT, CacheMode.RECORD), profile="free")
    prompt = PromptStore(ROOT / "prompts").load("doctor_probe", 1)
    gw.complete_structured(
        "cheap", ProbeResult, prompt.render({"n": "7"}), prompt_id=prompt.prompt_id, max_tokens=64
    )
    print(*sorted(p.relative_to(ROOT) for p in OUT.rglob("*.json")), sep="\n")


if __name__ == "__main__":
    main()
