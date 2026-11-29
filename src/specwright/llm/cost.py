"""Token/$/latency accounting with a hard per-run ceiling (PLAN §0A.9)."""

from __future__ import annotations

import json
import os
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from specwright.llm.profiles import Price
from specwright.llm.types import BudgetExceededError


@dataclass(frozen=True)
class CallRecord:
    task: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_s: float
    cached: bool
    attempt: int = 1  # >1 means a schema-repair retry
    valid: bool = True  # did this completion validate against the schema?
    fallback: bool = False
    recorded_usd: float = 0.0  # what a cached call cost when it was recorded


@dataclass
class Budget:
    max_usd: float = 0.0  # 0 = unlimited
    max_tokens: int = 0

    @classmethod
    def from_env(cls) -> Budget:
        return cls(
            max_usd=float(os.environ.get("SPECWRIGHT_MAX_USD", "0") or 0),
            max_tokens=int(os.environ.get("SPECWRIGHT_MAX_TOKENS", "0") or 0),
        )


def price_usd(
    prices: dict[str, Price], model: str, prompt_tokens: int, completion_tokens: int
) -> float:
    p = prices.get(model)
    if p is None:
        return 0.0
    return (prompt_tokens * p.input + completion_tokens * p.output) / 1_000_000


@dataclass
class CostTracker:
    budget: Budget = field(default_factory=Budget)
    trace_path: Path | None = None
    records: list[CallRecord] = field(default_factory=list)

    @property
    def live_usd(self) -> float:
        return sum(r.cost_usd for r in self.records if not r.cached)

    @property
    def live_tokens(self) -> int:
        return sum(r.prompt_tokens + r.completion_tokens for r in self.records if not r.cached)

    def check_budget(self) -> None:
        """Call *before* every live request."""
        b = self.budget
        if b.max_usd and self.live_usd >= b.max_usd:
            raise BudgetExceededError(f"run budget exhausted: ${self.live_usd:.4f} >= ${b.max_usd}")
        if b.max_tokens and self.live_tokens >= b.max_tokens:
            raise BudgetExceededError(
                f"run token budget exhausted: {self.live_tokens} >= {b.max_tokens}"
            )

    def add(self, rec: CallRecord) -> None:
        self.records.append(rec)
        if self.trace_path is not None:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self.trace_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(asdict(rec), sort_keys=True) + "\n")

    def summary(self) -> dict[str, Any]:
        live = [r for r in self.records if not r.cached]
        lat = sorted(r.latency_s for r in live)
        by_task: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for r in self.records:
            t = by_task[r.task]
            t["calls"] += 1
            t["cached_calls"] += r.cached
            t["tokens"] += r.prompt_tokens + r.completion_tokens
            t["usd"] += r.cost_usd
        first_try = [r for r in self.records if r.attempt == 1]
        return {
            "calls": len(self.records),
            "live_calls": len(live),
            "cached_calls": len(self.records) - len(live),
            "usd": round(sum(r.cost_usd for r in self.records), 6),
            "live_usd": round(self.live_usd, 6),
            "recorded_usd": round(sum(r.recorded_usd for r in self.records if r.cached), 6),
            "tokens": sum(r.prompt_tokens + r.completion_tokens for r in self.records),
            "retry_rate": (
                round(sum(r.attempt > 1 for r in self.records) / len(self.records), 4)
                if self.records
                else 0.0
            ),
            "first_try_schema_validity": (
                round(sum(r.valid for r in first_try) / len(first_try), 4) if first_try else None
            ),
            "latency_p50_s": round(statistics.median(lat), 3) if lat else None,
            "latency_p95_s": (
                round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 3) if lat else None
            ),
            "by_task": {k: dict(v) for k, v in by_task.items()},
        }
