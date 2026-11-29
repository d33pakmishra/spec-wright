from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from specwright.core import models as m
from specwright.core.schema import export_json_schemas, schema_for

REF = m.SourceRef(artifact_id="file:docs/prd.md", artifact_version="sha256:abc", quote="q")
PROV = m.Provenance(run_id="r_1", model="fake/model", prompt_version="generate_steps/v1")


def make_case(**over: object) -> m.TestCase:
    base: dict[str, object] = {
        "id": "TC-COND-coupons-011-BVA-max+1",
        "title": "Reject 11th unit",
        "requirement_ids": ["REQ-cart-001"],
        "condition_ids": ["COND-cart-001"],
        "technique": "BVA",
        "type": "boundary",
        "priority": "P1",
        "steps": [m.TestStep(action="Add 11 units", expected="Rejected")],
        "generated": PROV,
    }
    return m.TestCase(**{**base, **over})


def test_source_ref_quote_capped_and_span_validated() -> None:
    with pytest.raises(ValidationError):
        m.SourceRef(artifact_id="a", artifact_version="1", quote="x" * 201)
    with pytest.raises(ValidationError):
        m.SourceRef(artifact_id="a", artifact_version="1", span=(5, 2))
    assert m.SourceRef(artifact_id="a", artifact_version="1", span=(2, 2)).span == (2, 2)


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        m.SourceRef(artifact_id="a", artifact_version="1", hallucinated="x")  # type: ignore[call-arg]


def test_requirement_needs_valid_id_and_a_source() -> None:
    ok = m.Requirement(
        id="REQ-cart-001", statement="Max 10 per item", type="business_rule", source_refs=[REF]
    )
    assert ok.fingerprint == ""
    with pytest.raises(ValidationError):
        m.Requirement(id="R1", statement="x", type="functional", source_refs=[REF])
    with pytest.raises(ValidationError):
        m.Requirement(id="REQ-cart-001", statement="x", type="functional", source_refs=[])


def test_parameter_carries_inclusive_step_unit_source_origin() -> None:
    p = m.Parameter(
        name="cod_limit",
        type="number",
        maximum=50000,
        inclusive=m.InclusiveBounds(high=True),
        step=1,
        unit="INR",
        source_ref=REF,
        origin="openapi",
    )
    assert p.inclusive.low and p.inclusive.high
    assert p.unit == "INR" and p.origin == "openapi"
    assert m.Parameter(name="x", type="string").origin == "llm"


def test_parameter_supports_an_exclusive_bound() -> None:
    p = m.Parameter(
        name="qty", type="integer", minimum=1, maximum=10, inclusive=m.InclusiveBounds(high=False)
    )
    assert p.inclusive.low is True
    assert p.inclusive.high is False  # "fewer than 10"
    assert m.Parameter.model_validate_json(p.model_dump_json()).inclusive.high is False


def test_diagram_graph_rejects_dangling_edges_and_duplicate_nodes() -> None:
    nodes = [m.DiagramNode(id="a", label="A"), m.DiagramNode(id="b", label="B")]
    ok = m.DiagramGraph(
        artifact_id="x",
        diagram_type="state",
        nodes=nodes,
        edges=[m.DiagramEdge(source="a", target="b", label="go")],
        extraction_method="puml_parser",
    )
    assert ok.confidence == 1.0
    with pytest.raises(ValidationError):
        m.DiagramGraph(
            artifact_id="x",
            diagram_type="state",
            nodes=nodes,
            edges=[m.DiagramEdge(source="a", target="zzz")],
            extraction_method="puml_parser",
        )
    with pytest.raises(ValidationError):
        m.DiagramGraph(
            artifact_id="x",
            diagram_type="state",
            nodes=[*nodes, m.DiagramNode(id="a", label="dup")],
            edges=[],
            extraction_method="puml_parser",
        )


def test_confidence_bounds() -> None:
    with pytest.raises(ValidationError):
        m.DiagramGraph(
            artifact_id="x",
            diagram_type="other",
            nodes=[],
            edges=[],
            extraction_method="vision_llm",
            confidence=1.5,
        )


def test_testcase_requires_steps_and_requirements() -> None:
    assert make_case().status == "draft"
    with pytest.raises(ValidationError):
        make_case(steps=[])
    with pytest.raises(ValidationError):
        make_case(requirement_ids=[])
    with pytest.raises(ValidationError):
        make_case(id="bad-id")


def test_testcase_json_round_trip() -> None:
    case = make_case(test_data={"qty": 11})
    again = m.TestCase.model_validate_json(case.model_dump_json())
    assert again == case


def test_change_shape_matches_action() -> None:
    case = make_case()
    m.Change(action="ADD", after=case, rationale="new boundary")
    m.Change(action="UPDATE", test_id=case.id, before=case, after=case, rationale="value changed")
    m.Change(action="DEPRECATE", test_id=case.id, before=case, rationale="removed")
    m.Change(action="NO_CHANGE", rationale="cosmetic")
    with pytest.raises(ValidationError):
        m.Change(action="ADD", rationale="missing after")
    with pytest.raises(ValidationError):
        m.Change(action="UPDATE", after=case, rationale="missing before")
    with pytest.raises(ValidationError):
        m.Change(action="DEPRECATE", before=case, after=case, rationale="never delete/replace")
    with pytest.raises(ValidationError):
        m.Change(action="ADD", before=case, after=case, rationale="ADD has no before")


def test_run_request_defaults_match_plan() -> None:
    r = m.RunRequest(workflow="generate", scope=m.Scope(features=["returns"]))
    assert r.options.max_cases is None  # no silent cap (PLAN §0A.4, ADR 0002)
    assert r.options.prioritization == "p1_first_then_two_value_bva"
    assert r.options.require_approval is True
    assert r.options.formats == ["md", "json"]


def test_models_named_test_are_not_collected_by_pytest() -> None:
    for cls in (m.TestCase, m.TestStep, m.TestCondition, m.TestDesignSpec):
        assert cls.__test__ is False


def test_schema_export_is_deterministic_and_complete(tmp_path: Path) -> None:
    written = export_json_schemas(tmp_path)
    assert {p.name for p in written} == {f"{c.__name__}.schema.json" for c in m.EXPORTED_MODELS}
    again = export_json_schemas(tmp_path / "again")
    assert [p.read_text() for p in written] == [p.read_text() for p in again]


def test_committed_schemas_are_up_to_date() -> None:
    """Fails when models change without `make schemas`."""
    schemas = Path(__file__).resolve().parents[2] / "schemas"
    for model in m.EXPORTED_MODELS:
        path = schemas / f"{model.__name__}.schema.json"
        assert path.exists(), f"missing {path.name}: run `make schemas`"
        assert path.read_text(encoding="utf-8") == schema_for(model), (
            f"{path.name} is stale: run `make schemas`"
        )
