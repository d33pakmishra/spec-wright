# Progress / handoff

## Current phase
**Phase 0: awaiting independent re-review.** Review #1 (Opus) returned NOT COMPLETE (see "Review log").
Both blockers are now addressed: B2 (network in tests) is fixed, and B1 (corpus v1) is drafted
(Claude Opus, `draft: true`, documented deviation from §0A.1 in ADR 0003). Phase 0 is only complete
when a fresh Opus review says so, and then the owner corrects the corpus drafts. Phase 1 must not start before that.

## Done in Phase 0
- Repo skeleton: `uv` + Python 3.12, ruff, mypy (strict, whole repo), pytest + hypothesis + syrupy,
  pre-commit (local hooks only), `Makefile`, `.env.example`, committed `uv.lock`.
- `core/`: `models.py` (all §4 models + `RunRequest`), `ids.py` (derived IDs, §0A.4), `fingerprint.py`;
  JSON schemas committed in `schemas/` and checked for freshness by a test (`make schemas`).
- `llm/`: `gateway.py` (task classes -> profiles, structured-output ladder, repair retries, rate limit,
  backoff, context-window check, opt-in fallbacks), `cache.py` (auto/replay/record/off; replay miss
  fails loudly), `cost.py` (tokens/$/latency, run budget ceiling, JSONL trace), `prompts.py`
  (versioned prompt files, untrusted-data delimiting, system prompt cannot take variables),
  `profiles.py` + `models.yaml` (frontier/budget/free/local), `doctor.py` + `specwright doctor`.
- `evals/`: runner (`python -m evals.run`), result types with k/n + Wilson CI, `stats.py`
  (Wilson, bootstrap, exact McNemar, paired bootstrap), frozen dev/test split guard + test-split log,
  gold loader (draft items excluded from metrics), `compare.py`, `thresholds.yaml`, stub PUML suite.
- `bench/`: corpus folder layout (v1/v2/v3), one seed PUML , gold templates (all empty, `draft: true`),
  frozen `split.yaml`, `render_puml.py` (include scan + SANDBOX profile + PNG check), `fetch_plantuml.py`.
- `ingest/puml/`: `security.py` (rejects `!include*` / `!import`) and a STUB state-diagram parser.
- CI (`.github/workflows/ci.yml`): lint, test, eval-smoke, bench-render.

## Stubbed / not done (by design)
- PUML parser is a **stub**; real Lark grammar is Phase 1. PUML F1 here uses synthetic fixtures
  (`evals/fixtures/puml`), not benchmark gold.
- `make eval-full`, `make demo*` exit with "not implemented" (Phase 2-3).
- Corpus v1 is an **agent draft** (6 features, PRD, glossary, OpenAPI, 3 PUML + PNGs), all `draft: true`, not yet
  corrected by the owner. v2/v3 deltas, `existing_tests.xlsx`, DOCX, Confluence-export HTML and the adversarial
  pages are not written yet. Same-family drafting is a documented deviation (ADR 0003).
- `LiteLLMBackend` is untested against live providers (only its kwargs builder is unit-tested).
- Extras `specwright[docs,vision,api,mcp]` are not defined yet; they are added in the phase that needs them.
- Prompt freezing: `prompts/frozen.json` + a test exist but there is no `make` target to freeze yet.
- Verified in GitHub Actions only (not in the dev container): the PlantUML jar render (`bench-render` job: sha1-verified jar, SANDBOX profile, PNG magic check, `--check` mode so nothing is written). Docker render path is untested. CI actions are pinned to major tags, not SHAs.
- Lesson: bench tools must be run as `python -m bench.tools.<name>`; running by path breaks the `bench` import (caught by CI, regression test added).

## Decisions
- ADR [0001](adr/0001-parameter-inclusive-bounds.md): `Parameter.inclusive` is `{low, high}`.
- Cache key excludes the structured-output *mode*, so replay works across machines.
- `litellm` is a core dependency, imported lazily. It is loaded by `doctor` and capability lookups
  (not by replay). It is always used with its **bundled** cost map (`LITELLM_LOCAL_MODEL_COST_MAP=True`),
  because by default importing it downloads the map from GitHub. `tests/conftest.py` blocks non-local
  sockets so any test that touches the network fails. Consider an extra if install size matters.
- Ruff `E501` is off; the formatter owns line length. Ruff never formats `*.md` (it rewrites the spec's code blocks).
- ADR [0002](adr/0002-replace-max-cases-cap.md): `max_cases` is optional, with a prioritisation policy (§0A.4).
- ADR [0003](adr/0003-corpus-drafted-by-claude-opus.md): corpus drafted by Claude Opus although the generator is Claude (deviation from §0A.1).
- `judge` and `vision` never fall back to the profile default (a judge equal to the generator is circular;
  a text-only default is not a VLM). Unset means `TaskNotConfiguredError`; `doctor` shows `(not configured)`.

## Review log
**Opus review #1: NOT COMPLETE.** Blocking: B1 corpus v1 not committed (open, owner decision), B2 unit tests made
network calls via litellm's remote cost map (fixed: bundled map, socket guard in `tests/conftest.py`).
Fixed from the non-blocking list: smoke gate passing on zero items; fingerprints ignoring `< > = !=`;
USD budget silently $0 for unpriced paid models (now fails); replay reported $0 (now `recorded_usd`);
untrusted-data delimiter closable in other cases/spacing; PlantUML scanner missing `%load_json`, `%getenv`,
`%file_exists`, `<img:` and BOM/zero-width tricks; judge/vision silently reusing the generator/default;
`max_cases=60` cap (ADR 0002); split guard CLI-only (now in `load_gold`); ladder step-down not remembered,
`_mark_invalid` misattribution, per-provider rate limiter, schema missing from token estimate, loopback
`api_base` not treated as local, any BadRequest treated as "mode unsupported"; exclusive-bound test; a real
replay-cache integration test with a committed recording; "Flipkart-style/Amazon-like" wording in the corpus README.
Corpus draft review aids: `bench/corpus/v1/README.md` has a key-limits table (a review aid, NOT gold; ingest only
`v1/files/`). Judgement calls to check first: COD orders become `Paid` at place-order while the payment stays
`PENDING`; return-to-origin is `Shipped -> Cancelled` (no RTO state); order state = least advanced shipment;
COD limit ₹50,000 lives in the markdown and is expressed in the API only via `PAYMENT_COD_NOT_AVAILABLE`;
`prd.md`/`glossary.md` use `split: shared`; several worked examples (MOV, FEST10 rounding, return-window date)
are close to answers and may be removed.
Known and deliberately not changed: the grammar-constrained rung is still folded into `json_schema`;
`TestCase.id` only checks the `TC-` prefix (imported tests may not have derived IDs); the whole of Phase 0
landed as one large commit (process: later phases get one capability per commit/PR); the default `$` budget
is unlimited unless `SPECWRIGHT_MAX_USD` is set (nothing loads `.env` yet).

## Open questions for the owner
1. **Package name.** `specwright` is **already taken on PyPI**. Pick a name before the first public push
   (`pyproject.toml` has a placeholder comment). GitHub repo is `spec-wright`.
2. **Licence** for code (none chosen) and for the corpus (CC-BY-4.0 intended).
3. **Model IDs** in `models.yaml` marked `VERIFY` (Gemini, Groq, DeepSeek, OpenAI judge, Ollama tags):
   run `specwright doctor --probe` with your keys and fix them. Only the Anthropic IDs come from the environment.
4. **Judge model** for the local profile (currently shares the generator; `doctor` warns).
5. **Correct the corpus v1 drafts** (every file is `draft: true`) and flip the flag. Test-split gold stays hand-written by you.

## Needs your input: golden labels (I will not fabricate these)
In `bench/gold/`, all templates are empty. Suggested order (REVIEW #1; dev split first so evals run early):
1. `requirements.yaml` for **cart, coupons, returns** (about 10 each), with verbatim `source_quote`s.
2. `parameters.yaml` for the same features: bounds, `max_inclusive`/`min_inclusive`, `step`, `unit`.
3. `state_graphs.yaml` for the order and payment lifecycles, hand-written (not from the parser).
4. Later: `maintenance.yaml` (>= 10 cosmetic/no-op deltas), `injection.yaml` (>= 20 canary cases),
   `judge_calibration.jsonl`. **Test-split** gold (payments, order-management, checkout) is written by you
   without looking at pipeline output. Quote state names in YAML (`"On"`, `"Off"`).

## Next 3 tasks (Phase 1, start only when Phase 0 is accepted)
1. Local-folder connector + Markdown/OpenAPI parsers + chunker + SQLite store (formats in the §0A.12 order).
2. Real PUML Lark parser (state + activity first), reusing `ingest/puml/security.py`; replace the stub and
   keep the stub's fixtures as regression tests.
3. Install `testsmith`, run it on one corpus feature, write `docs/prior-art.md` (§0B.4, due before Phase 2).
