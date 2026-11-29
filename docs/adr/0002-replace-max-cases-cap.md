# 0002: `RunOptions.max_cases` is optional and paired with a prioritisation policy

## Context
PLAN §7A.2 sketches `max_cases: int = 60`. PLAN §0A.4 (review issue #5) replaces the hard
`max_cases_per_feature` cap with an explicit prioritisation policy, because the number and identity
of cases is decided by technique math, and a silent cap makes sync/maintenance diffs unstable.

## Decision
`max_cases` defaults to `None` (no cap). When set, the `prioritization` policy
(`p1_first_then_two_value_bva`: keep P1 first, then reduce 3-value BVA to 2-value) decides what is
dropped, and every dropped case must be logged (implemented with the generation workflow, Phase 2).

## Consequences
- Callers cannot rely on a default ceiling of 60 cases; use `--max-cases` deliberately.
- `schemas/RunRequest.schema.json` changed; `specwright.yaml`'s `generation.max_cases_per_feature` is removed from the example.
