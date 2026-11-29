"""Parameter merging: OpenAPI constraints take precedence over LLM-extracted ones (PLAN §0A.5).

Pure. A conflict (both sources set a field, to different values) is reported so it can land in
``conflicts.md`` (§0A.10) instead of silently picking one."""

from __future__ import annotations

from dataclasses import dataclass

from specwright.core.models import Parameter

_CONSTRAINT_FIELDS = (
    "type",
    "minimum",
    "maximum",
    "inclusive",
    "pattern",
    "enum_values",
    "nullable",
)
_FILL_FIELDS = ("step", "unit", "partitions", "boundaries", "source_ref")


@dataclass(frozen=True)
class ParamConflict:
    name: str
    field: str
    openapi: object
    llm: object


def merge_parameters(
    openapi: list[Parameter], llm: list[Parameter]
) -> tuple[list[Parameter], list[ParamConflict]]:
    """Merge by parameter name. OpenAPI wins on constraints; the LLM may only *add* what OpenAPI
    cannot express (step, unit, partitions, boundaries). Parameters only the LLM found are kept."""
    by_name = {p.name: p for p in openapi}
    merged: list[Parameter] = list(openapi)
    conflicts: list[ParamConflict] = []
    for lp in llm:
        op = by_name.get(lp.name)
        if op is None:
            merged.append(lp)
            continue
        updates: dict[str, object] = {}
        for f in _FILL_FIELDS:
            if not getattr(op, f) and getattr(lp, f):
                updates[f] = getattr(lp, f)
        for f in _CONSTRAINT_FIELDS:
            a, b = getattr(op, f), getattr(lp, f)
            if b not in (None, [], False) and a not in (None, [], False) and a != b:
                conflicts.append(ParamConflict(lp.name, f, a, b))
        if updates:
            merged[merged.index(op)] = op.model_copy(update=updates)
    return merged, conflicts
