# Gold labels

**Owner-authored.** Nothing in this directory may be fabricated by a coding agent (AGENTS.md).
Agents may add templates and clearly marked drafts (`draft: true`); the owner verifies and flips the flag.

| File | What | Needed for |
|---|---|---|
| `split.yaml` | Frozen dev/test split by feature | everything |
| `requirements.yaml` | Atomic requirements with source quotes | requirement P/R, citation validity |
| `parameters.yaml` | Parameters (bounds, inclusive, step, unit) | parameter-extraction accuracy |
| `conditions.yaml` | Expected conditions / boundary values | technique correctness (Phase 2) |
| `state_graphs.yaml` | Hand-written state graphs | state coverage |
| `maintenance.yaml` | Per delta: expected impacted tests + action | maintenance P/R, false-change rate |
| `injection.yaml` | >= 20 canary cases | security eval |
| `judge_calibration.jsonl` | Rubric ratings of generated tests | judge calibration (Phase 3) |
| `audit.yaml`, `retrieval_qrels.yaml` | Phase 4 / deferred | |

Rules (PLAN §0A.1-0A.2): tune only on `dev`; write `test` gold without looking at pipeline output;
every test-split run is logged in `evals/test_split_log.jsonl`. Validate with
`uv run python -m evals.gold_check`.

Suggested order (REVIEW.md #1): write dev-split gold for cart, coupons, returns first so evals run early.

> **YAML gotcha:** bare `On`/`Off`/`Yes`/`No` parse as booleans (YAML 1.1). Always quote state names in gold files.
