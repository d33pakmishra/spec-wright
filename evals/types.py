"""Result types shared by every eval suite (PLAN §8.6)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class MetricValue(BaseModel):
    """One metric. Report ``k/n`` and a 95% CI whenever the metric is a proportion (§0A.3)."""

    model_config = ConfigDict(extra="forbid")

    value: float
    k: int | None = None
    n: int | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    deterministic: bool = True  # only deterministic metrics may gate CI (§0A.3)
    note: str = ""


class EvalResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suite: str
    metrics: dict[str, MetricValue]
    per_item: list[dict[str, Any]] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)
