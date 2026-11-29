# 0001: `Parameter.inclusive` is a two-field object, not a bool

## Context
PLAN §0A.5 requires `Parameter` to carry `inclusive`. A single boolean cannot express common
real constraints: "at least 1, fewer than 10" has an inclusive low bound and an exclusive high bound,
and BVA picks different values for each (`min`, `min+step` vs `max-step`, `max`).

## Decision
`Parameter.inclusive` is `InclusiveBounds(low: bool = True, high: bool = True)`. The field name and
intent from §0A.5 are unchanged; `step`, `unit`, `source_ref` and an `origin` marker
(`openapi` | `llm` | `manual`, for "OpenAPI constraints win") sit next to it.

## Consequences
- LLM extraction prompts must fill two flags per range; the parameter-extraction accuracy metric
  scores them separately (`min_inclusive`, `max_inclusive` in `bench/gold/parameters.yaml`).
- Generated JSON schema (`schemas/Parameter.schema.json`) is slightly nested; keep per-call schemas
  flat by asking the LLM for `min_inclusive` / `max_inclusive` and mapping them in code.
