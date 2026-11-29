"""Node/edge precision-recall-F1 between two diagram graphs."""

from __future__ import annotations

from dataclasses import dataclass

from specwright.core.fingerprint import normalize_text
from specwright.core.models import DiagramGraph


@dataclass(frozen=True)
class PRF:
    precision: float
    recall: float
    f1: float
    tp: int
    fp: int
    fn: int


def prf(predicted: set[object], gold: set[object]) -> PRF:
    tp = len(predicted & gold)
    fp, fn = len(predicted - gold), len(gold - predicted)
    p = tp / (tp + fp) if tp + fp else (1.0 if not gold else 0.0)
    r = tp / (tp + fn) if tp + fn else 1.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return PRF(p, r, f, tp, fp, fn)


def node_set(g: DiagramGraph) -> set[object]:
    return {n.id for n in g.nodes}


def edge_set(g: DiagramGraph) -> set[object]:
    return {(e.source, e.target, normalize_text(e.label or "")) for e in g.edges}


def graph_prf(pred: DiagramGraph, gold: DiagramGraph) -> tuple[PRF, PRF]:
    return prf(node_set(pred), node_set(gold)), prf(edge_set(pred), edge_set(gold))
