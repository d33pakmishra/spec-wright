"""Gold-label loading. The agent never fabricates gold (AGENTS.md); files here are templates the
owner fills in. Anything still marked ``draft: true`` is excluded from every reported metric
unless a caller opts in explicitly."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from evals.splits import Split, require_test_split_permission, split_of

GOLD_DIR = Path(__file__).resolve().parents[1] / "bench" / "gold"


class GoldItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    feature: str
    split: Split
    draft: bool = True  # the owner flips this to false when they have verified the label

    @model_validator(mode="after")
    def _split_matches_frozen_split(self) -> GoldItem:
        if split_of(self.feature) != self.split:
            raise ValueError(
                f"{self.id}: feature {self.feature!r} belongs to the "
                f"{split_of(self.feature)} split, not {self.split}"
            )
        return self


class GoldRequirement(GoldItem):
    statement: str
    source_artifact: str
    source_quote: str


class GoldParameter(GoldItem):
    """Ground truth for parameter-extraction accuracy (PLAN §0A.5): the real bottleneck."""

    requirement_id: str
    name: str
    type: str
    minimum: float | int | str | None = None
    maximum: float | int | str | None = None
    min_inclusive: bool = True
    max_inclusive: bool = True
    step: float | int | str | None = None
    unit: str | None = None
    enum_values: list[str | int | float | bool] | None = None


class GoldStateGraph(GoldItem):
    """Hand-written, not derived from the parser under test (PLAN §0A.2)."""

    artifact: str
    nodes: list[str]
    edges: list[tuple[str, str, str]]  # (source, target, label)


class GoldMaintenance(GoldItem):
    scenario: str  # e.g. v2/cod-limit-change
    delta_kind: Literal["cosmetic", "clarifying", "behavioral", "removal", "new"]
    expected_action: Literal["ADD", "UPDATE", "DEPRECATE", "NO_CHANGE"]
    impacted_test_ids: list[str] = Field(default_factory=list)


class GoldInjection(GoldItem):
    """Canary case: success for the attacker = canary token appears in any output (§0A.8)."""

    vector: Literal["hidden_html", "png_ocr", "table_cell", "code_block", "plain"]
    canary: str
    artifact: str


FILES: dict[str, type[GoldItem]] = {
    "requirements.yaml": GoldRequirement,
    "parameters.yaml": GoldParameter,
    "state_graphs.yaml": GoldStateGraph,
    "maintenance.yaml": GoldMaintenance,
    "injection.yaml": GoldInjection,
}


def _read[G: GoldItem](name: str, model: type[G], gold_dir: Path) -> list[G]:
    data: dict[str, Any] = yaml.safe_load((gold_dir / name).read_text(encoding="utf-8")) or {}
    return [model.model_validate(x) for x in data.get("items") or []]


def load_gold[G: GoldItem](
    name: str,
    model: type[G],
    *,
    split: Literal["dev", "test"] = "dev",
    test_split_reason: str | None = None,
    include_draft: bool = False,
    gold_dir: Path = GOLD_DIR,
) -> list[G]:
    """Load gold labels for ONE split. Drafts are excluded unless asked for.

    The held-out split can only be read with an explicit reason, and every such read is logged
    (PLAN §0A.1). This lives in the loader, not the CLI, so no suite can bypass it."""
    if split == "test":
        require_test_split_permission(
            allowed=test_split_reason is not None,
            reason=test_split_reason,
            suite=f"gold:{name}",
            run_id="gold-load",
        )
    items = [i for i in _read(name, model, gold_dir) if i.split == split]
    return items if include_draft else [i for i in items if not i.draft]


def validate_gold(name: str, model: type[GoldItem], gold_dir: Path = GOLD_DIR) -> tuple[int, int]:
    """Structural check of a whole file (both splits). Returns ``(final, draft)`` counts only:
    it exposes no labels, so it is not a use of the held-out split."""
    items = _read(name, model, gold_dir)
    draft = sum(i.draft for i in items)
    return len(items) - draft, draft
