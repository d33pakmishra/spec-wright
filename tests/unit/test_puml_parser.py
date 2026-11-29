from __future__ import annotations

import contextlib
from pathlib import Path

import pytest
from bench.tools.synth.puml import random_state_diagram
from hypothesis import given, settings
from hypothesis import strategies as st

from specwright.core.models import DiagramGraph
from specwright.ingest.parsers.puml import parse_puml
from specwright.ingest.puml.parser import parse_puml_source, split_label, unsupported_syntax
from specwright.ingest.puml.security import PumlSecurityError
from specwright.ingest.types import RawDocument

ROOT = Path(__file__).resolve().parents[2]
PUML_DIR = ROOT / "bench/corpus/v1/files/puml"


def one(body: str) -> DiagramGraph:
    graphs = parse_puml_source(f"@startuml\n{body}\n@enduml")
    assert len(graphs) == 1
    return graphs[0]


def edges(g: DiagramGraph) -> list[tuple[str, str, str | None]]:
    return [(e.source, e.target, e.label) for e in g.edges]


# ------------------------------------------------------------------ state diagrams
def test_state_arrow_styles_and_reverse_arrows() -> None:
    g = one(
        "state A\nA --> B : a\nB -> C : b\nC ---> D : c\nD -down-> E : d\nE -[#red]-> F : e\nG <-- F : f\nF ..> H : g"
    )
    assert g.diagram_type == "state"
    assert edges(g) == [
        ("A", "B", "a"),
        ("B", "C", "b"),
        ("C", "D", "c"),
        ("D", "E", "d"),
        ("E", "F", "e"),
        ("F", "G", "f"),
        ("F", "H", "g"),
    ]
    assert unsupported_syntax(g) == 0


def test_event_guard_action_split() -> None:
    g = one("state A\nA --> B : coin [balance >= 5] / unlock gate")
    e = g.edges[0]
    assert (e.label, e.guard, e.action) == ("coin", "balance >= 5", "unlock gate")
    assert split_label("only event") == ("only event", None, None)
    assert split_label("[g] / a") == (None, "g", "a")
    assert split_label(None) == (None, None, None)


def test_quoted_names_aliases_descriptions_and_stereotypes() -> None:
    g = one(
        'state "Long name" as L <<choice>>\nstate Plain\n[*] --> L\nL --> Plain : go\nL : waits for input'
    )
    assert {n.id: n.label for n in g.nodes}["L"] == "Long name"
    assert next(n for n in g.nodes if n.id == "L").attrs["description"] == "waits for input"
    assert ("L", "Plain", "go") in edges(g)


def test_initial_and_final_share_one_top_level_node() -> None:
    g = one("[*] --> A\nA --> [*] : done")
    assert [n.id for n in g.nodes].count("[*]") == 1
    assert ("[*]", "A", None) in edges(g)
    assert ("A", "[*]", "done") in edges(g)


def test_composite_states_scope_their_pseudo_nodes() -> None:
    g = one("state Outer {\n  [*] --> Inner\n  Inner --> [*]\n}\n[*] --> Outer")
    ids = {n.id for n in g.nodes}
    assert {"Outer", "Outer.[*]", "Inner", "[*]"} <= ids
    assert next(n for n in g.nodes if n.id == "Outer").kind == "composite"
    assert unsupported_syntax(g) == 0


def test_unbalanced_composite_is_reported() -> None:
    assert unsupported_syntax(one("state X {\n[*] --> A")) == 1
    assert unsupported_syntax(one("state A\nA --> B\n}")) == 1


def test_parallel_edges_with_different_labels_are_both_kept() -> None:
    g = one("state A\nA --> B : first\nA --> B : second")
    assert edges(g) == [("A", "B", "first"), ("A", "B", "second")]


# ------------------------------------------------------------------ sequence diagrams
def test_sequence_participants_messages_groups_and_reverse() -> None:
    g = one(
        'actor Buyer\nparticipant "Order Service" as OS\nparticipant Gateway\n'
        "Buyer -> OS : place order\nOS -> Gateway : charge\nalt payment ok\n"
        "Gateway --> OS : captured\nelse payment failed\nGateway --> OS : declined\nend\n"
        "OS <- Gateway : receipt\nOS -> OS : audit"
    )
    assert g.diagram_type == "sequence"
    assert {n.id: n.label for n in g.nodes} == {
        "Buyer": "Buyer",
        "OS": "Order Service",
        "Gateway": "Gateway",
    }
    assert edges(g) == [
        ("Buyer", "OS", "place order"),
        ("OS", "Gateway", "charge"),
        ("Gateway", "OS", "captured"),
        ("Gateway", "OS", "declined"),
        ("Gateway", "OS", "receipt"),
        ("OS", "OS", "audit"),
    ]
    guards = [e.guard for e in g.edges]
    assert guards[2] == "alt payment ok"
    assert guards[3] == "alt else payment failed"
    assert guards[4] is None  # group closed


def test_sequence_arrow_variants() -> None:
    g = one("participant A\nparticipant B\nA ->> B : x\nA -->> B : y\nB ->x A : z")
    assert len(g.edges) == 3
    assert unsupported_syntax(g) == 0


# ------------------------------------------------------------------ activity diagrams
def test_activity_if_else_merges_and_labels() -> None:
    g = one("start\nif (valid?) then (yes)\n  :accept;\nelse (no)\n  :reject;\nendif\n:log;\nstop")
    assert g.diagram_type == "activity"
    by_label = {n.label: n.id for n in g.nodes}
    outs = {
        (
            next(n.label for n in g.nodes if n.id == e.source),
            e.label,
            next(n.label for n in g.nodes if n.id == e.target),
        )
        for e in g.edges
    }
    assert ("valid?", "yes", "accept") in outs
    assert ("valid?", "no", "reject") in outs
    assert ("accept", None, "log") in outs
    assert ("reject", None, "log") in outs
    assert by_label["stop"]


def test_activity_if_without_else_has_an_implicit_path() -> None:
    g = one("start\nif (x?) then (yes)\n  :a;\nendif\n:b;\nstop")
    labels = {n.id: n.label for n in g.nodes}
    got = {(labels[e.source], e.e if False else e.label, labels[e.target]) for e in g.edges}
    assert ("x?", None, "b") in got  # decision skips straight to what follows


def test_activity_elseif_chain() -> None:
    g = one("start\nif (a?) then (1)\n:A;\nelseif (b?) then (2)\n:B;\nelse (3)\n:C;\nendif\nstop")
    labels = {n.id: n.label for n in g.nodes}
    got = {(labels[e.source], e.label, labels[e.target]) for e in g.edges}
    assert {("a?", "1", "A"), ("a?", None, "b?"), ("b?", "2", "B"), ("b?", "3", "C")} <= got
    assert unsupported_syntax(g) == 0


def test_activity_while_repeat_fork_switch() -> None:
    g = one(
        "start\nwhile (more?) is (yes)\n:work;\nendwhile (no)\n"
        "repeat\n:try;\nrepeat while (failed?) is (yes)\n"
        "fork\n:left;\nfork again\n:right;\nend fork\n"
        "switch (kind?)\ncase (A)\n:a;\ncase (B)\n:b;\nendswitch\nstop"
    )
    labels = {n.id: n.label for n in g.nodes}
    got = {(labels[e.source], e.label, labels[e.target]) for e in g.edges}
    assert ("more?", "yes", "work") in got
    assert ("work", None, "more?") in got  # loop-back edge
    assert ("failed?", "yes", "try") in got  # repeat-while back edge
    assert ("fork", None, "left") in got
    assert ("fork", None, "right") in got
    assert ("left", None, "join") in got
    assert ("kind?", "A", "a") in got
    assert ("kind?", "B", "b") in got
    assert unsupported_syntax(g) == 0


def test_activity_multiline_action_and_arrow_label_and_swimlanes() -> None:
    g = one(
        "|Buyer|\nstart\n:first line\nsecond line;\n-> after;\n:next;\npartition P {\n:inside;\n}\nstop"
    )
    labels = {n.id: n.label for n in g.nodes}
    assert "first line second line" in labels.values()
    got = {(labels[e.source], e.label, labels[e.target]) for e in g.edges}
    assert ("first line second line", "after", "next") in got
    assert unsupported_syntax(g) == 0


def test_activity_unbalanced_blocks_are_reported_not_guessed() -> None:
    assert unsupported_syntax(one("start\nif (x?) then (yes)\n:a;")) >= 1
    assert unsupported_syntax(one("start\nendif\n:a;")) >= 1


# ------------------------------------------------------------------ robustness / security
def test_unsupported_syntax_is_reported_and_lowers_confidence() -> None:
    g = one("state A\nA --> B : ok\nthis is not plantuml at all\n!$x = 5\n")
    assert unsupported_syntax(g) == 2
    assert g.confidence == pytest.approx(0.9)
    assert ("A", "B", "ok") in edges(g)  # supported parts still extracted


def test_confidence_has_a_floor() -> None:
    assert one(
        "state A\n" + "\n".join(f"garbage {i} !!" for i in range(40))
    ).confidence == pytest.approx(0.3)


def test_comments_notes_skinparams_titles_are_ignored_silently() -> None:
    g = one(
        "' a comment\n/' block\ncomment '/\ntitle My diagram\nskinparam monochrome true\n"
        "skinparam state {\n  BackgroundColor red\n}\nnote right of A : hi\nnote left of A\n  multi\nend note\n"
        "legend\nstuff\nendlegend\n!pragma layout smetana\nhide empty description\nstate A\nA --> B"
    )
    assert edges(g) == [("A", "B", None)]
    assert unsupported_syntax(g) == 0


@pytest.mark.parametrize(
    "line",
    [
        "!include /etc/passwd",
        "!includeurl http://x.example/a",
        "title %load_json('/etc/passwd')",
        "A --> B : <img:/etc/passwd>",
    ],
)
def test_forbidden_constructs_are_rejected_before_parsing(line: str) -> None:
    with pytest.raises(PumlSecurityError):
        parse_puml_source(f"@startuml\n{line}\n@enduml")


def test_multiple_diagrams_and_missing_block() -> None:
    gs = parse_puml_source(
        "@startuml\nstate A\nA --> B\n@enduml\n@startuml\nparticipant X\nX -> X : self\n@enduml"
    )
    assert [g.diagram_type for g in gs] == ["state", "sequence"]
    assert gs[1].artifact_id.endswith("#2")
    assert parse_puml_source("no diagram here") == []


def test_oversized_source_is_refused() -> None:
    with pytest.raises(ValueError, match="exceeds"):
        parse_puml_source("@startuml\n" + "A --> B\n" * 200_000 + "@enduml")


def test_parse_is_deterministic() -> None:
    src = (PUML_DIR / "payment_lifecycle.puml").read_text()
    assert [g.model_dump() for g in parse_puml_source(src)] == [
        g.model_dump() for g in parse_puml_source(src)
    ]


# ------------------------------------------------------------------ real corpus
@pytest.mark.parametrize("name", ["order_lifecycle", "payment_lifecycle", "coupon_eligibility"])
def test_corpus_diagrams_parse_with_no_unsupported_syntax(name: str) -> None:
    g = parse_puml_source((PUML_DIR / f"{name}.puml").read_text(), name)[0]
    assert unsupported_syntax(g) == 0
    assert g.confidence == 1.0
    assert g.edges


def test_corpus_state_diagrams_have_the_documented_states() -> None:
    order = parse_puml_source((PUML_DIR / "order_lifecycle.puml").read_text())[0]
    assert {"Created", "Paid", "Packed", "Shipped", "Delivered", "Cancelled", "Returned"} <= {
        n.id for n in order.nodes
    }
    pay = parse_puml_source((PUML_DIR / "payment_lifecycle.puml").read_text())[0]
    parallel = [e for e in pay.edges if (e.source, e.target) == ("Pending", "Captured")]
    assert len(parallel) == 2  # two distinct triggers, kept as two edges


def test_parsed_document_has_a_description_chunk_with_valid_span() -> None:
    p = PUML_DIR / "payment_lifecycle.puml"
    d = parse_puml(RawDocument(uri=p.name, data=p.read_bytes(), mime="text/plain", version="v"))
    assert d.diagrams
    assert d.artifact.metadata["source"].startswith("@startuml")
    assert d.chunks
    for c in d.chunks:
        s, e = c.source_ref.span or (0, 0)
        assert d.text[s:e] == c.text
        assert c.modality == "diagram"
    assert "Pending -> Captured" in d.text
    assert d.warnings == []


# ------------------------------------------------------------------ seeded round trip
@pytest.mark.parametrize("seed", range(40))
def test_round_trip_random_state_diagrams(seed: int) -> None:
    src, gold = random_state_diagram(seed)
    g = parse_puml_source(src)[0]
    key = lambda e: (e.source, e.target, e.label or "", e.guard or "", e.action or "")  # noqa: E731
    assert sorted(map(key, g.edges)) == sorted(map(key, gold.edges))
    assert unsupported_syntax(g) == 0


@settings(max_examples=60, deadline=None)
@given(st.text(max_size=300))
def test_arbitrary_text_never_crashes_the_parser(body: str) -> None:
    with contextlib.suppress(PumlSecurityError):
        parse_puml_source(f"@startuml\n{body}\n@enduml")
