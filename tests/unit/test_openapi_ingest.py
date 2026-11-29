from __future__ import annotations

from pathlib import Path

import pytest

from specwright.core.models import InclusiveBounds, Parameter
from specwright.core.parameters import merge_parameters
from specwright.ingest.parsers.openapi import OpenAPIError, parse_openapi, to_core_parameters
from specwright.ingest.types import RawDocument

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "bench/corpus/v1/files/openapi/shopnova.openapi.yaml"

MINI = """
openapi: 3.0.3
info: {title: Mini, version: "1"}
paths:
  /items/{id}:
    parameters:
      - {name: id, in: path, required: true, schema: {type: string, pattern: '^[0-9]{6}$'}}
    post:
      operationId: addItem
      summary: Add
      parameters:
        - {name: limit, in: query, schema: {type: integer, minimum: 1, maximum: 10, exclusiveMaximum: true}}
        - {name: q, in: query, schema: {type: integer, exclusiveMinimum: 0, maximum: 5}}
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [qty, mode]
              properties:
                qty: {type: integer, minimum: 1, maximum: 10}
                mode: {type: string, enum: [UPI, CARD, COD]}
                tags: {type: array, minItems: 1, maxItems: 3, items: {type: string}}
                lines:
                  type: array
                  maxItems: 50
                  items:
                    type: object
                    required: [sku]
                    properties:
                      sku: {type: string, minLength: 8, maxLength: 20}
      responses:
        '201': {description: ok}
        '422':
          description: limits
          content:
            application/json:
              schema:
                allOf:
                  - {$ref: '#/components/schemas/Error'}
                  - type: object
                    properties:
                      code: {type: string, enum: [QTY_RANGE, MODE_BAD]}
components:
  schemas:
    Error:
      type: object
      required: [code]
      properties:
        code: {type: string}
        message: {type: string}
"""


def parse(text: str):  # type: ignore[no-untyped-def]
    return parse_openapi(
        RawDocument(uri="mini.yaml", data=text.encode(), mime="yaml", version="v1")
    )


def op(doc, name: str):  # type: ignore[no-untyped-def]
    return next(o for o in doc.api_ops if o.operation_id == name)


def test_parameters_bounds_exclusivity_and_required() -> None:
    o = op(parse(MINI), "addItem")
    by = {p.name: p for p in o.params}
    assert by["id"].required and by["id"].pattern == "^[0-9]{6}$"  # path-level param inherited
    assert (by["limit"].minimum, by["limit"].maximum) == (1, 10)
    assert by["limit"].exclusive_maximum and not by["limit"].exclusive_minimum  # 3.0 boolean form
    assert by["q"].minimum == 0 and by["q"].exclusive_minimum  # 3.1 numeric form
    assert by["qty"].required and by["qty"].location == "body"
    assert by["mode"].enum == ["UPI", "CARD", "COD"]
    assert not by["tags"].required  # optional in MINI; an array of scalars is one parameter
    assert (by["tags"].minimum, by["tags"].maximum) == (1, 3)
    assert by["lines[].sku"].min_length == 8
    assert by["lines[]"].maximum == 50


def test_allof_refinement_keeps_the_enum_from_the_later_branch() -> None:
    """Regression: the base Error.code (no enum) used to shadow the refining branch."""
    o = op(parse(MINI), "addItem")
    r = next(r for r in o.responses if r.status == "422")
    assert r.error_codes == ["MODE_BAD", "QTY_RANGE"]


def test_text_chunks_and_spans_are_consistent() -> None:
    d = parse(MINI)
    assert len(d.chunks) == 1
    c = d.chunks[0]
    s, e = c.source_ref.span or (0, 0)
    assert d.text[s:e] == c.text
    assert c.modality == "api_op"
    assert c.source_ref.element_id == "addItem"
    assert "range [1, 10)" in c.text  # exclusive upper bound is visible in the rendering
    assert "QTY_RANGE" in c.text


def test_remote_and_cyclic_refs_are_refused_not_followed() -> None:
    spec = """
openapi: 3.0.3
info: {title: x, version: "1"}
paths:
  /a:
    get:
      operationId: a
      parameters:
        - {name: p, in: query, schema: {$ref: 'http://evil.example/schema.json'}}
        - {name: c, in: query, schema: {$ref: '#/components/schemas/Loop'}}
      responses: {'200': {description: ok}}
components:
  schemas:
    Loop: {$ref: '#/components/schemas/Loop'}
"""
    d = parse(spec)
    assert any(w.startswith("remote_ref_refused:") for w in d.warnings)
    assert any(w.startswith("ref_cycle_or_depth:") for w in d.warnings)


def test_not_openapi_and_bad_yaml_raise() -> None:
    with pytest.raises(OpenAPIError, match="not an OpenAPI"):
        parse("just: a mapping\n")
    with pytest.raises(OpenAPIError, match="invalid YAML"):
        parse("a: [unclosed\n")


def test_oversized_spec_is_refused() -> None:
    with pytest.raises(OpenAPIError, match="exceeds"):
        parse_openapi(
            RawDocument(uri="x", data=b"x" * (10 * 1024 * 1024 + 1), mime="y", version="v")
        )


def test_core_parameters_carry_openapi_origin_and_inclusivity() -> None:
    d = parse(MINI)
    params = {p.name: p for p in to_core_parameters(op(d, "addItem"), d.artifact)}
    assert params["limit"].origin == "openapi"
    assert params["limit"].inclusive == InclusiveBounds(low=True, high=False)
    assert params["limit"].step == 1  # integers have an obvious step
    assert params["mode"].type == "enum"
    assert params["qty"].source_ref is not None
    assert params["qty"].source_ref.element_id == "addItem:body:qty"


def test_real_spec_parses_with_all_operations_and_codes() -> None:
    d = parse_openapi(RawDocument(uri=SPEC.name, data=SPEC.read_bytes(), mime="yaml", version="v"))
    assert len(d.api_ops) == 14
    assert d.warnings == []
    add = op(d, "addCartItem")
    qty = next(p for p in add.params if p.name == "quantity")
    assert (qty.minimum, qty.maximum, qty.location) == (1, 10, "body")
    codes = {c for r in add.responses for c in r.error_codes}
    assert {"CART_QTY_OUT_OF_RANGE", "CART_LINE_LIMIT", "VALIDATION_ERROR"} <= codes
    for o in d.api_ops:  # every operation is retrievable text with a valid span
        chunk = next(c for c in d.chunks if c.source_ref.element_id == o.operation_id)
        s, e = chunk.source_ref.span or (0, 0)
        assert d.text[s:e] == chunk.text


def test_parse_is_deterministic() -> None:
    assert parse(MINI).model_dump() == parse(MINI).model_dump()


# ---- OpenAPI wins over LLM-extracted constraints (PLAN §0A.5) ---------------------------


def P(name: str, **kw: object) -> Parameter:
    return Parameter(name=name, type=str(kw.pop("type", "integer")), **kw)


def test_openapi_constraints_win_and_llm_only_fills_gaps() -> None:
    api = [P("qty", minimum=1, maximum=10, origin="openapi")]
    llm = [P("qty", minimum=1, maximum=12, unit="items", step=1), P("coupon", type="string")]
    merged, conflicts = merge_parameters(api, llm)
    qty = next(p for p in merged if p.name == "qty")
    assert qty.maximum == 10  # OpenAPI wins
    assert qty.unit == "items"  # the LLM adds what OpenAPI cannot express
    assert qty.step == 1
    assert [c.name for c in merged] == ["qty", "coupon"]  # LLM-only parameters are kept
    assert [(c.field, c.openapi, c.llm) for c in conflicts] == [("maximum", 10, 12)]


def test_no_conflict_when_sources_agree() -> None:
    api = [P("qty", minimum=1, maximum=10, origin="openapi")]
    merged, conflicts = merge_parameters(api, [P("qty", minimum=1, maximum=10)])
    assert conflicts == []
    assert merged == api
