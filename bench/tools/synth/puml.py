"""Synthetic PlantUML diagrams with a known graph: render -> parse -> compare (round trip)."""

from __future__ import annotations

import random

from specwright.core.models import DiagramEdge, DiagramGraph, DiagramNode

ARROWS = ["-->", "->", "--->", "-down->", "-[#blue]->", "..>", "-right->", "-up->"]
LABELS = ["", "go", "timeout after 5 s", "retry", "payment captured or COD confirmed", "a, b & c"]
GUARDS = ["", "", "n < 3", "balance >= 5"]
ACTIONS = ["", "", "", "notify buyer"]


def random_state_diagram(seed: int) -> tuple[str, DiagramGraph]:
    """A seeded state diagram as PlantUML source plus the graph it must parse to."""
    rng = random.Random(seed)  # noqa: S311 - not security
    names = [f"S{i}" for i in range(rng.randint(2, 9))]
    lines = ["@startuml", "' synthetic", "!pragma layout smetana", "state S0"]
    nodes: dict[str, DiagramNode] = {}
    edges: list[DiagramEdge] = []
    seen: set[tuple[str, str, str, str, str]] = set()

    def node(nid: str) -> None:
        nodes.setdefault(
            nid,
            DiagramNode(id=nid, label=nid, kind="initial_or_final" if nid == "[*]" else "state"),
        )

    node("S0")
    for _ in range(rng.randint(1, 24)):
        a, b = rng.choice([*names, "[*]"]), rng.choice([*names, "[*]"])
        label, guard, action = rng.choice(LABELS), rng.choice(GUARDS), rng.choice(ACTIONS)
        key = (a, b, label, guard, action)
        if key in seen:
            continue
        seen.add(key)
        text = label + (f" [{guard}]" if guard else "") + (f" / {action}" if action else "")
        lines.append(
            f"{a} {rng.choice(ARROWS)} {b}" + (f" : {text.strip()}" if text.strip() else "")
        )
        node(a)
        node(b)
        edges.append(
            DiagramEdge(
                source=a, target=b, label=label or None, guard=guard or None, action=action or None
            )
        )
    lines.append("@enduml")
    graph = DiagramGraph(
        artifact_id=f"synthetic:state:{seed}",
        diagram_type="state",
        nodes=list(nodes.values()),
        edges=edges,
        extraction_method="puml_parser",
    )
    return "\n".join(lines), graph
