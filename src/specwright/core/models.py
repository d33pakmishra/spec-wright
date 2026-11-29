"""Canonical data model (PLAN §4, as amended by §0A).

One set of Pydantic models; Markdown / Gherkin / XLSX / CSV are *views* of these. Every LLM
output is validated against one of these (or a small flat model derived from them).

Notes on deviations and additions from the sketch in PLAN §4 (see docs/adr/0001):
* ``Parameter`` carries ``inclusive``, ``step``, ``unit``, ``source_ref`` and ``origin`` (§0A.5).
* Condition/test IDs are derived (see :mod:`specwright.core.ids`), validated here by pattern.
* ``Requirement`` / ``TestCase`` fingerprints default to ``""`` and are filled by
  :mod:`specwright.core.fingerprint` helpers so models stay pure data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, ClassVar, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from specwright.core import ids

# --------------------------------------------------------------------------------------
# Shared types
# --------------------------------------------------------------------------------------

Technique = Literal[
    "EP", "BVA", "decision_table", "state_transition", "pairwise", "error_guessing", "use_case"
]
Priority = Literal["P1", "P2", "P3"]
Scalar = int | float | str | bool
Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _check_req_id(v: str) -> str:
    if not ids.REQ_ID_RE.match(v):
        raise ValueError(f"invalid requirement id {v!r} (expected REQ-<feature>-<nnn>)")
    return v


def _check_cond_id(v: str) -> str:
    if not ids.COND_ID_RE.match(v):
        raise ValueError(f"invalid condition id {v!r} (expected COND-<feature>-<nnn>)")
    return v


def _check_test_id(v: str) -> str:
    if not v.startswith("TC-"):
        raise ValueError(f"invalid test id {v!r} (expected TC-...)")
    return v


RequirementId = Annotated[str, AfterValidator(_check_req_id)]
ConditionId = Annotated[str, AfterValidator(_check_cond_id)]
TestId = Annotated[str, AfterValidator(_check_test_id)]


class SpecModel(BaseModel):
    """Base: strict about unknown fields, so typos and hallucinated keys fail validation."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# --------------------------------------------------------------------------------------
# Provenance
# --------------------------------------------------------------------------------------


class SourceRef(SpecModel):
    """Pointer to supporting evidence. ``quote`` is snapped to the real source span (§0A.6)."""

    artifact_id: str = Field(description='Stable id, e.g. "confluence:12345" or "file:docs/prd.md"')
    artifact_version: str = Field(description="Confluence version number or content hash")
    section_id: str | None = Field(default=None, description="Heading-path slug")
    span: tuple[int, int] | None = Field(
        default=None, description="Char offsets in the normalised text, [start, end)"
    )
    element_id: str | None = Field(
        default=None, description="Diagram node/edge id, OpenAPI operationId or table cell"
    )
    quote: str | None = Field(default=None, max_length=200, description="Supporting text")

    @model_validator(mode="after")
    def _span_ordered(self) -> Self:
        if self.span is not None:
            start, end = self.span
            if start < 0 or end < start:
                raise ValueError(f"invalid span {self.span}")
        return self


class Provenance(SpecModel):
    """Who/what produced an object. ``model='imported'`` marks imported existing tests."""

    run_id: str
    model: str
    prompt_version: str | None = None
    profile: str | None = None
    timestamp: datetime = Field(default_factory=_utcnow)


# --------------------------------------------------------------------------------------
# Ingestion
# --------------------------------------------------------------------------------------


class Artifact(SpecModel):
    id: str
    kind: Literal["confluence", "markdown", "docx", "pdf", "image", "puml", "openapi", "testsuite"]
    title: str
    uri: str
    version: str
    content_hash: str
    fetched_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)


class Chunk(SpecModel):
    id: str
    artifact_id: str
    section_path: list[str]
    text: str
    modality: Literal["text", "table", "diagram", "image_desc", "api_op", "test"]
    content_hash: str
    source_ref: SourceRef


class DiagramNode(SpecModel):
    id: str
    label: str
    kind: str = "state"
    attrs: dict[str, str] = Field(default_factory=dict)


class DiagramEdge(SpecModel):
    source: str
    target: str
    label: str | None = None
    guard: str | None = None
    action: str | None = None


class DiagramGraph(SpecModel):
    artifact_id: str
    diagram_type: Literal["sequence", "state", "activity", "flowchart", "er", "wireframe", "other"]
    nodes: list[DiagramNode]
    edges: list[DiagramEdge]
    extraction_method: Literal["puml_parser", "vision_llm", "vision_llm+ocr"]
    confidence: Confidence = 1.0

    @model_validator(mode="after")
    def _edges_reference_nodes(self) -> Self:
        node_ids = [n.id for n in self.nodes]
        if len(set(node_ids)) != len(node_ids):
            raise ValueError("duplicate node ids")
        known = set(node_ids)
        for e in self.edges:
            if e.source not in known or e.target not in known:
                raise ValueError(f"edge {e.source}->{e.target} references an unknown node")
        return self


# --------------------------------------------------------------------------------------
# Requirements and test design
# --------------------------------------------------------------------------------------


class Requirement(SpecModel):
    id: RequirementId
    statement: str = Field(min_length=1)
    type: Literal["functional", "nonfunctional", "business_rule", "constraint"]
    acceptance_criteria: list[str] = Field(default_factory=list)
    priority: Priority | None = None
    source_refs: list[SourceRef] = Field(min_length=1)
    fingerprint: str = ""


class InclusiveBounds(SpecModel):
    """Whether the stated min/max are themselves valid ("up to 50,000" => high inclusive)."""

    low: bool = True
    high: bool = True


class Partition(SpecModel):
    name: str
    validity: Literal["valid", "invalid"]
    description: str = ""
    representative: Scalar | None = None


class Parameter(SpecModel):
    """An input the deterministic technique tools operate on (PLAN §0A.5).

    ``min-1`` on a currency or date is undefined without ``step``; whether a bound is
    included is undefined without ``inclusive``. Constraints from OpenAPI (``origin='openapi'``)
    take precedence over LLM-extracted ones (``origin='llm'``).
    """

    name: str
    type: Literal["integer", "number", "string", "boolean", "enum", "date", "datetime"]
    minimum: int | float | str | None = None
    maximum: int | float | str | None = None
    inclusive: InclusiveBounds = Field(default_factory=InclusiveBounds)
    step: int | float | str | None = Field(
        default=None, description="Smallest meaningful increment (e.g. 1, 0.01, 'P1D')"
    )
    unit: str | None = None
    enum_values: list[Scalar] | None = None
    pattern: str | None = None
    nullable: bool = False
    partitions: list[Partition] = Field(default_factory=list)
    boundaries: list[Scalar] = Field(default_factory=list)
    source_ref: SourceRef | None = None
    origin: Literal["openapi", "llm", "manual"] = "llm"


class TestCondition(SpecModel):
    __test__: ClassVar[bool] = False  # not a pytest class

    id: ConditionId
    requirement_ids: list[RequirementId] = Field(min_length=1)
    description: str
    technique: Technique
    parameters: list[Parameter] = Field(default_factory=list)
    source_refs: list[SourceRef] = Field(default_factory=list)


class Risk(SpecModel):
    description: str
    likelihood: Literal["low", "medium", "high"] = "medium"
    impact: Literal["low", "medium", "high"] = "medium"
    mitigation: str | None = None


class FeatureSection(SpecModel):
    feature: str
    requirement_ids: list[RequirementId]
    conditions: list[TestCondition]
    techniques: list[Technique]
    coverage_target: str = ""


class TestDesignSpec(SpecModel):
    __test__: ClassVar[bool] = False

    id: str
    title: str
    scope: list[str]
    out_of_scope: list[str] = Field(default_factory=list)
    features: list[FeatureSection]
    approach: str = ""
    risks: list[Risk] = Field(default_factory=list)
    entry_exit_criteria: list[str] = Field(default_factory=list)
    traceability: list[tuple[RequirementId, ConditionId]] = Field(default_factory=list)
    generated: Provenance


# --------------------------------------------------------------------------------------
# Test cases
# --------------------------------------------------------------------------------------


class TestStep(SpecModel):
    __test__: ClassVar[bool] = False

    action: str
    expected: str
    data: dict[str, Any] | None = None
    source_refs: list[SourceRef] = Field(default_factory=list)


class TestCase(SpecModel):
    __test__: ClassVar[bool] = False

    id: TestId
    title: str
    objective: str = ""
    requirement_ids: list[RequirementId] = Field(min_length=1)
    condition_ids: list[ConditionId] = Field(default_factory=list)
    technique: str
    type: Literal["positive", "negative", "boundary", "state", "integration"]
    priority: Priority
    preconditions: list[str] = Field(default_factory=list)
    steps: list[TestStep] = Field(min_length=1)
    test_data: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    status: Literal["draft", "approved", "deprecated"] = "draft"
    needs_review: bool = Field(
        default=False, description="True when an expected result lacks a citation (§6C)"
    )
    version: int = Field(default=1, ge=1)
    fingerprint: str = ""
    generated: Provenance


# --------------------------------------------------------------------------------------
# Maintenance
# --------------------------------------------------------------------------------------


class DocDelta(SpecModel):
    artifact_id: str
    section_id: str | None = None
    kind: Literal["cosmetic", "clarifying", "behavioral", "removal", "new"]
    before_hash: str | None = None
    after_hash: str | None = None
    diff: str = ""


class Change(SpecModel):
    action: Literal["ADD", "UPDATE", "DEPRECATE", "NO_CHANGE"]
    test_id: TestId | None = None
    before: TestCase | None = None
    after: TestCase | None = None
    rationale: str
    triggered_by: list[SourceRef] = Field(default_factory=list)
    confidence: Confidence = 1.0

    @model_validator(mode="after")
    def _shape_matches_action(self) -> Self:
        need_before = self.action in {"UPDATE", "DEPRECATE"}
        need_after = self.action in {"ADD", "UPDATE"}
        if need_before and self.before is None:
            raise ValueError(f"{self.action} requires 'before'")
        if need_after and self.after is None:
            raise ValueError(f"{self.action} requires 'after'")
        if self.action == "ADD" and self.before is not None:
            raise ValueError("ADD must not have 'before'")
        if self.action == "DEPRECATE" and self.after is not None:
            raise ValueError("DEPRECATE must not have 'after' (deprecate, never delete)")
        return self


class Changeset(SpecModel):
    id: str
    base_snapshot: str
    doc_deltas: list[DocDelta] = Field(default_factory=list)
    changes: list[Change] = Field(default_factory=list)
    status: Literal["proposed", "approved", "applied", "rejected"] = "proposed"


# --------------------------------------------------------------------------------------
# Run contract (PLAN §7A.2)
# --------------------------------------------------------------------------------------


class Scope(SpecModel):
    features: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    requirement_ids: list[str] = Field(default_factory=list)
    query: str | None = None


class RunOptions(SpecModel):
    techniques: list[Technique] | None = None
    formats: list[str] = Field(default_factory=lambda: ["md", "json"])
    # §0A.4: the case count comes from technique math. A cap is optional and is applied by an
    # explicit policy that logs every dropped case; it is never a silent truncation.
    max_cases: int | None = Field(default=None, ge=1)
    prioritization: Literal["p1_first_then_two_value_bva"] = "p1_first_then_two_value_bva"
    include_existing_suite: bool = True
    require_approval: bool = True
    dry_run: bool = False


class RunRequest(SpecModel):
    workflow: Literal["generate", "sync", "audit", "ingest"]
    scope: Scope = Field(default_factory=Scope)
    options: RunOptions = Field(default_factory=RunOptions)


# Models exported as JSON Schema into ``schemas/`` (see specwright.core.schema).
EXPORTED_MODELS: tuple[type[SpecModel], ...] = (
    SourceRef,
    Provenance,
    Artifact,
    Chunk,
    DiagramGraph,
    Requirement,
    Parameter,
    TestCondition,
    TestDesignSpec,
    TestStep,
    TestCase,
    DocDelta,
    Change,
    Changeset,
    RunRequest,
)
