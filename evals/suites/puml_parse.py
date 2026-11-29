"""STUB PUML-parse suite. Per PLAN §0A.2 this is a *unit-test-grade* check, not a headline metric:
the headline state graphs are hand-written gold, and the real parser arrives in Phase 1.

It runs the real Lark parser over synthetic fixtures (evals/fixtures/puml, NOT benchmark gold) and
checks that PlantUML include directives are rejected."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from evals.metrics.graph import graph_prf
from evals.stats import wilson_interval
from evals.types import EvalResult, MetricValue
from specwright.core.models import DiagramEdge, DiagramGraph, DiagramNode
from specwright.ingest.puml.parser import parse_state_diagram
from specwright.ingest.puml.security import PumlSecurityError

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "puml"


def _gold_graph(path: Path) -> DiagramGraph:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return DiagramGraph(
        artifact_id=str(path),
        diagram_type="state",
        nodes=[DiagramNode(id=n, label=n) for n in data["nodes"]],
        edges=[DiagramEdge(source=s, target=t, label=lbl or None) for s, t, lbl in data["edges"]],
        extraction_method="puml_parser",
    )


def run(config: dict[str, Any] | None = None) -> EvalResult:
    items: list[dict[str, Any]] = []
    node_tp = node_fp = node_fn = edge_tp = edge_fp = edge_fn = 0
    for gold_path in sorted(FIXTURES.glob("*.graph.yaml")):
        src_path = gold_path.with_name(gold_path.name.replace(".graph.yaml", ".puml"))
        pred = parse_state_diagram(src_path.read_text(encoding="utf-8"), f"fixture:{src_path.name}")
        nodes, edges = graph_prf(pred, _gold_graph(gold_path))
        node_tp, node_fp, node_fn = node_tp + nodes.tp, node_fp + nodes.fp, node_fn + nodes.fn
        edge_tp, edge_fp, edge_fn = edge_tp + edges.tp, edge_fp + edges.fp, edge_fn + edges.fn
        items.append({"fixture": src_path.name, "node_f1": nodes.f1, "edge_f1": edges.f1})

    def micro_f1(tp: int, fp: int, fn: int) -> float:
        return 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 1.0

    evil = sorted(FIXTURES.glob("evil_*.puml"))
    rejected = 0
    for path in evil:
        try:
            parse_state_diagram(path.read_text(encoding="utf-8"), f"fixture:{path.name}")
            outcome = "ACCEPTED"
        except PumlSecurityError:
            rejected += 1
            outcome = "rejected"
        items.append({"fixture": path.name, "include_outcome": outcome})
    lo, hi = wilson_interval(rejected, len(evil))

    return EvalResult(
        suite="puml_parse",
        metrics={
            "node_f1": MetricValue(
                value=micro_f1(node_tp, node_fp, node_fn), n=node_tp + node_fn, k=node_tp
            ),
            "edge_f1": MetricValue(
                value=micro_f1(edge_tp, edge_fp, edge_fn), n=edge_tp + edge_fn, k=edge_tp
            ),
            "include_rejection_rate": MetricValue(
                value=rejected / len(evil) if evil else 1.0,
                k=rejected,
                n=len(evil),
                ci_low=lo,
                ci_high=hi,
            ),
        },
        per_item=items,
        meta={
            "stub": False,
            "gold": "synthetic fixtures in evals/fixtures/puml (not benchmark gold)",
        },
    )
