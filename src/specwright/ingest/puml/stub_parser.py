"""STUB: minimal state-diagram parser, used only so the eval harness has something to score.

The real parser (Lark grammar for sequence/state/activity, PLAN §5.2) lands in Phase 1.
Supported here: ``[*] --> A``, ``A --> B : label``, ``state A``, ``state "Long name" as A``,
and ``A : description``. Everything else is ignored (the real parser must log it).
"""

from __future__ import annotations

import re

from specwright.core.models import DiagramEdge, DiagramGraph, DiagramNode
from specwright.ingest.puml.security import assert_safe

_TRANSITION = re.compile(r"^\s*(\[\*\]|\w+)\s*-+>\s*(\[\*\]|\w+)\s*(?::\s*(.+?))?\s*$")
_STATE = re.compile(r'^\s*state\s+(?:"([^"]+)"\s+as\s+(\w+)|(\w+))\s*$')


def parse_state_diagram(source: str, artifact_id: str = "file:stub.puml") -> DiagramGraph:
    assert_safe(source, name=artifact_id)
    labels: dict[str, str] = {}
    edges: list[DiagramEdge] = []
    for line in source.splitlines():
        if (m := _STATE.match(line)) is not None:
            ident = m.group(2) or m.group(3)
            labels[ident] = m.group(1) or ident
        elif (m := _TRANSITION.match(line)) is not None:
            src, dst, label = m.group(1), m.group(2), m.group(3)
            for ident in (src, dst):
                labels.setdefault(ident, ident)
            edges.append(DiagramEdge(source=src, target=dst, label=label))
    nodes = [DiagramNode(id=i, label=lbl) for i, lbl in labels.items()]
    return DiagramGraph(
        artifact_id=artifact_id,
        diagram_type="state",
        nodes=nodes,
        edges=edges,
        extraction_method="puml_parser",
        confidence=0.5,  # stub
    )
