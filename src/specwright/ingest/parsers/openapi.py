"""OpenAPI parser: one chunk per operation, constraints extracted without an LLM (PLAN §5.2).

* Local ``$ref`` only (``#/...``). Remote refs are refused (SSRF) and reported as warnings.
* ``allOf`` is merged; 3.0 boolean and 3.1 numeric ``exclusiveMinimum/Maximum`` are both handled.
* Error codes are read from enums on response properties named ``code`` / ``errorCode``.
* ``ParsedDocument.text`` is the concatenation of the operation summaries, so spans and quotes work
  exactly as for Markdown; structured ``ApiOperation`` records feed the technique tools by id.
"""

from __future__ import annotations

import json
from typing import Any

import yaml

from specwright.core.fingerprint import content_hash
from specwright.core.models import Artifact, Parameter, SourceRef
from specwright.core.models import InclusiveBounds as Inclusive
from specwright.ingest.chunking import _make_chunk
from specwright.ingest.types import (
    ApiOperation,
    ApiParam,
    ApiResponse,
    ParsedDocument,
    RawDocument,
    Section,
    normalize_doc_text,
)

MAX_BYTES = 10 * 1024 * 1024
MAX_REF_DEPTH = 32
METHODS = ("get", "put", "post", "delete", "patch", "head", "options")
_ERROR_PROPS = {"code", "errorcode", "error_code"}


class OpenAPIError(ValueError):
    pass


class _Resolver:
    def __init__(self, root: dict[str, Any], warnings: list[str]) -> None:
        self.root, self.warnings = root, warnings

    def deref(self, node: Any, depth: int = 0, seen: tuple[str, ...] = ()) -> Any:
        while isinstance(node, dict) and "$ref" in node:
            ref = str(node["$ref"])
            if not ref.startswith("#/"):
                self.warnings.append(f"remote_ref_refused:{ref[:80]}")
                return {}
            if ref in seen or depth > MAX_REF_DEPTH:
                self.warnings.append(f"ref_cycle_or_depth:{ref}")
                return {}
            target: Any = self.root
            for part in ref[2:].split("/"):
                part = part.replace("~1", "/").replace("~0", "~")
                if not isinstance(target, dict) or part not in target:
                    self.warnings.append(f"unresolved_ref:{ref}")
                    return {}
                target = target[part]
            seen, depth, node = (*seen, ref), depth + 1, target
        return node

    def schema(self, node: Any, depth: int = 0, seen: tuple[str, ...] = ()) -> dict[str, Any]:
        """Resolve refs and merge ``allOf`` into one flat schema (properties/required/enum...)."""
        node = self.deref(node, depth, seen)
        if not isinstance(node, dict):
            return {}
        own = {k: v for k, v in node.items() if k != "allOf"}
        merged: dict[str, Any] = {}
        props: dict[str, Any] = {}
        req: list[str] = []
        for part in [*(node.get("allOf") or []), own]:  # later parts refine earlier ones
            sub = self.schema(part, depth + 1, seen) if part is not own else part
            for name, prop in (sub.get("properties") or {}).items():
                prev = self.schema(props.get(name, {}), depth + 1, seen)
                props[name] = {**prev, **self.schema(prop, depth + 1, seen)}  # key-wise refinement
            req += sub.get("required") or []
            merged.update({k: v for k, v in sub.items() if k not in {"properties", "required"}})
        if props:
            merged["properties"] = props
        if req:
            merged["required"] = sorted(set(req))
        return merged


def _constraints(schema: dict[str, Any]) -> dict[str, Any]:
    lo, hi = schema.get("minimum"), schema.get("maximum")
    ex_lo, ex_hi = schema.get("exclusiveMinimum"), schema.get("exclusiveMaximum")
    excl_min = excl_max = False
    if isinstance(ex_lo, bool):  # OpenAPI 3.0: boolean modifier
        excl_min = ex_lo
    elif isinstance(ex_lo, int | float):  # 3.1 / JSON Schema: the bound itself
        lo, excl_min = ex_lo, True
    if isinstance(ex_hi, bool):
        excl_max = ex_hi
    elif isinstance(ex_hi, int | float):
        hi, excl_max = ex_hi, True
    return {
        "minimum": lo,
        "maximum": hi,
        "exclusive_minimum": excl_min,
        "exclusive_maximum": excl_max,
        "min_length": schema.get("minLength"),
        "max_length": schema.get("maxLength"),
        "pattern": schema.get("pattern"),
        "enum": schema.get("enum"),
        "nullable": bool(schema.get("nullable", False)),
    }


def _flatten_body(
    res: _Resolver,
    schema: dict[str, Any],
    prefix: str,
    required: bool,
    out: list[ApiParam],
    depth: int = 0,
) -> None:
    if depth > 6:
        return
    schema = res.schema(schema)
    typ = str(schema.get("type") or ("object" if "properties" in schema else "string"))
    if typ == "object" and schema.get("properties"):
        req = set(schema.get("required", []))
        for name, sub in sorted(schema["properties"].items()):
            _flatten_body(
                res,
                sub,
                f"{prefix}.{name}" if prefix else name,
                name in req and required,
                out,
                depth + 1,
            )
        return
    if typ == "array":
        items = res.schema(schema.get("items", {}))
        c = _constraints(schema)
        if items.get("type") == "object" or "properties" in items:
            if schema.get("minItems") is not None or schema.get("maxItems") is not None:
                out.append(
                    ApiParam(
                        name=f"{prefix}[]",
                        location="body",
                        type="array",
                        required=required,
                        minimum=schema.get("minItems"),
                        maximum=schema.get("maxItems"),
                        description="array size (minItems/maxItems)",
                    )
                )
            _flatten_body(res, items, f"{prefix}[]", required, out, depth + 1)
            return
        out.append(
            ApiParam(
                name=prefix or "body",
                location="body",
                type="array",
                required=required,
                minimum=schema.get("minItems"),
                maximum=schema.get("maxItems"),
                enum=items.get("enum"),
                pattern=items.get("pattern"),
                description=str(schema.get("description", "")),
            )
        )
        del c
        return
    out.append(
        ApiParam(
            name=prefix or "body",
            location="body",
            type=typ,
            required=required,
            description=str(schema.get("description", "")),
            **_constraints(schema),
        )
    )


def _error_codes(res: _Resolver, response: dict[str, Any]) -> list[str]:
    codes: list[str] = []
    for media in (response.get("content") or {}).values():
        sch = res.schema((media or {}).get("schema", {}))
        for name, sub in (sch.get("properties") or {}).items():
            if str(name).lower() in _ERROR_PROPS:
                enum = res.schema(sub).get("enum")
                if enum:
                    codes += [str(c) for c in enum]
    codes += [str(c) for c in response.get("x-error-codes", []) or []]
    return sorted(set(codes))


def parse_operations(spec: dict[str, Any], warnings: list[str]) -> list[ApiOperation]:
    res = _Resolver(spec, warnings)
    ops: list[ApiOperation] = []
    for path, item in sorted((spec.get("paths") or {}).items()):
        item = res.deref(item)
        shared = [res.deref(p) for p in item.get("parameters", []) or []]
        for method in METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            op_id = str(op.get("operationId") or f"{method}_{path.strip('/').replace('/', '_')}")
            params: dict[tuple[str, str], ApiParam] = {}
            for raw in [*shared, *(res.deref(p) for p in op.get("parameters", []) or [])]:
                sch = res.schema(raw.get("schema", {}))
                p = ApiParam(
                    name=str(raw["name"]),
                    location=str(raw.get("in", "query")),
                    type=str(sch.get("type", "string")),
                    required=bool(raw.get("required", False)) or raw.get("in") == "path",
                    description=str(raw.get("description", "")),
                    **_constraints(sch),
                )
                params[(p.location, p.name)] = p  # operation-level overrides path-level
            body = res.deref(op.get("requestBody", {}))
            for media in (body.get("content") or {}).values():
                flat: list[ApiParam] = []
                _flatten_body(
                    res,
                    (media or {}).get("schema", {}),
                    "",
                    bool(body.get("required", False)),
                    flat,
                )
                for p in flat:
                    params[("body", p.name)] = p
                break  # first media type is enough
            responses = [
                ApiResponse(
                    status=str(code),
                    description=str(res.deref(r).get("description", "")),
                    error_codes=_error_codes(res, res.deref(r)),
                )
                for code, r in sorted(
                    (op.get("responses") or {}).items(), key=lambda kv: str(kv[0])
                )
            ]
            ops.append(
                ApiOperation(
                    operation_id=op_id,
                    method=method.upper(),
                    path=str(path),
                    summary=str(op.get("summary", "")),
                    params=list(params.values()),
                    responses=responses,
                )
            )
    return ops


def _bounds(p: ApiParam) -> str:
    parts: list[str] = []
    if p.minimum is not None or p.maximum is not None:
        lo = "" if p.minimum is None else f"{p.minimum}"
        hi = "" if p.maximum is None else f"{p.maximum}"
        lb = "(" if p.exclusive_minimum else "["
        rb = ")" if p.exclusive_maximum else "]"
        parts.append(f"range {lb}{lo}, {hi}{rb}")
    if p.min_length is not None or p.max_length is not None:
        parts.append(
            f"length {p.min_length if p.min_length is not None else 0}..{p.max_length if p.max_length is not None else '*'}"
        )
    if p.pattern:
        parts.append(f"pattern {p.pattern}")
    if p.enum:
        parts.append("enum " + "|".join(str(e) for e in p.enum))
    if p.nullable:
        parts.append("nullable")
    return "; ".join(parts)


def render_operation(op: ApiOperation) -> str:
    lines = [f"{op.method} {op.path} ({op.operation_id}): {op.summary}".rstrip(": ")]
    if op.params:
        lines.append("Parameters:")
        for p in op.params:
            req = "required" if p.required else "optional"
            lines.append(f"- {p.name} ({p.location}, {p.type}, {req}) {_bounds(p)}".rstrip())
    if op.responses:
        lines.append("Responses:")
        for r in op.responses:
            codes = f" codes: {', '.join(r.error_codes)}" if r.error_codes else ""
            lines.append(f"- {r.status}: {r.description}{codes}".rstrip())
    return "\n".join(lines)


def parse_openapi(raw: RawDocument, artifact_id: str | None = None) -> ParsedDocument:
    if len(raw.data) > MAX_BYTES:
        raise OpenAPIError(f"{raw.uri}: exceeds {MAX_BYTES} bytes")
    try:
        spec = yaml.safe_load(raw.data.decode("utf-8", errors="replace"))
    except yaml.YAMLError as exc:
        raise OpenAPIError(f"{raw.uri}: invalid YAML/JSON: {exc}") from exc
    if not isinstance(spec, dict) or not ("openapi" in spec or "swagger" in spec):
        raise OpenAPIError(f"{raw.uri}: not an OpenAPI document")
    warnings: list[str] = []
    ops = parse_operations(spec, warnings)

    aid = artifact_id or f"file:{raw.uri}"
    artifact = Artifact(
        id=aid,
        kind="openapi",
        title=str((spec.get("info") or {}).get("title", raw.uri)),
        uri=raw.uri,
        version=raw.version,
        content_hash=content_hash(raw.data),
        fetched_at=raw.fetched_at,
        metadata={
            **raw.metadata,
            "openapi": str(spec.get("openapi", spec.get("swagger"))),
            "api_version": str((spec.get("info") or {}).get("version", "")),
        },
    )
    text = ""
    sections: list[Section] = []
    chunks = []
    for op in ops:
        body = render_operation(op)
        start = len(text)
        text += body + "\n\n"
        sec = Section(
            id=op.operation_id,
            path=["API", op.operation_id],
            level=2,
            start=start,
            end=len(text),
            text=body,
        )
        sections.append(sec)
        chunk = _make_chunk(artifact, sec, 1, body, (start, start + len(body)), "api_op")
        chunk.source_ref = SourceRef(
            artifact_id=aid,
            artifact_version=raw.version,
            section_id=op.operation_id,
            span=(start, start + len(body)),
            element_id=op.operation_id,
            quote=" ".join(body.split())[:200],
        )
        chunks.append(chunk)
    return ParsedDocument(
        artifact=artifact,
        text=normalize_doc_text(text),
        sections=sections,
        chunks=chunks,
        api_ops=ops,
        warnings=sorted(set(warnings)),
    )


_TYPES = {
    "integer": "integer",
    "number": "number",
    "boolean": "boolean",
    "string": "string",
    "array": "string",
}


def to_core_parameters(op: ApiOperation, artifact: Artifact) -> list[Parameter]:
    """Deterministic ``Parameter`` records (origin=openapi) for the technique tools."""
    out: list[Parameter] = []
    for p in op.params:
        ptype = "enum" if p.enum else _TYPES.get(p.type, "string")
        out.append(
            Parameter(
                name=p.name,
                type=ptype,
                minimum=p.minimum,
                maximum=p.maximum,
                inclusive=Inclusive(low=not p.exclusive_minimum, high=not p.exclusive_maximum),
                step=1 if p.type == "integer" else None,
                enum_values=p.enum,
                pattern=p.pattern,
                nullable=p.nullable,
                source_ref=SourceRef(
                    artifact_id=artifact.id,
                    artifact_version=artifact.version,
                    element_id=f"{op.operation_id}:{p.location}:{p.name}",
                ),
                origin="openapi",
            )
        )
    return out


def dumps(op: ApiOperation) -> str:  # used by the store
    return json.dumps(op.model_dump(), sort_keys=True)
