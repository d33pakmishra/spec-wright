"""Frozen dev/test split by feature (PLAN §0A.1). Every test-split run is logged."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import yaml

ROOT = Path(__file__).resolve().parents[1]
SPLIT_FILE = ROOT / "bench" / "gold" / "split.yaml"
TEST_SPLIT_LOG = ROOT / "evals" / "test_split_log.jsonl"

Split = Literal["dev", "test"]


class SplitError(RuntimeError):
    pass


def load_split(path: Path = SPLIT_FILE) -> dict[str, list[str]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    dev, test = list(data["dev"]), list(data["test"])
    if overlap := set(dev) & set(test):
        raise SplitError(f"features in both splits: {sorted(overlap)}")
    return {"dev": dev, "test": test}


def split_of(feature: str, path: Path = SPLIT_FILE) -> Split:
    s = load_split(path)
    if feature in s["dev"]:
        return "dev"
    if feature in s["test"]:
        return "test"
    raise SplitError(f"feature {feature!r} is not in the frozen split; add it deliberately")


def require_test_split_permission(
    *, allowed: bool, reason: str | None, suite: str, run_id: str, log: Path = TEST_SPLIT_LOG
) -> None:
    """Running anything on the held-out split needs an explicit flag and a reason, and is logged."""
    if not allowed or not reason:
        raise SplitError(
            "refusing to touch the held-out test split without --allow-test-split and --reason"
        )
    entry = {
        "ts": datetime.now(UTC).isoformat(),
        "suite": suite,
        "run_id": run_id,
        "reason": reason,
    }
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")
