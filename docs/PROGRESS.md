# Progress / handoff

## Current phase
**Phase 0: COMPLETE.** Independent Opus review #2 returned COMPLETE with no blocking issues (review #1 had
returned NOT COMPLETE; see "Review log"). Accept criteria: `make test` green (154 tests), `make eval-smoke`
writes a summary and gates on non-zero data, corpus v1 committed (agent draft, `draft: true`, ADR 0003).
The three bugs review #2 found were fixed after its sign-off (fingerprint `!=`, budget-after-call, judge/pipeline
collision) and are covered by tests; that last commit was not re-reviewed.
**Phase 1 may start**, with the follow-ups listed under "Next 3 tasks". The owner still needs to correct the corpus
drafts; that is not a Phase 0 blocker.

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
- `bench/`: corpus folder layout (v1/v2/v3), three draft PUML diagrams + PNGs, gold templates (all empty, `draft: true`),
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
- Verified in GitHub Actions only (not in the dev container): the PlantUML jar render (`bench-render` job: checksum-verified jar (sha256, sha1 fallback, retries flaky checksum 404s), SANDBOX profile, PNG magic check, `--check` mode so nothing is written). Docker render path is untested. CI actions are pinned to major tags, not SHAs.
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

**Opus review #2: COMPLETE (no blockers).** Verified: no network in tests (audit-hook probe), gates, replay,
scanner, split guard, gateway fixes, corpus consistency (59 error codes map to identical HTTP statuses in md and
OpenAPI), PNGs byte-identical to a fresh render, gold still empty, spec files unmodified, CI green on 9c26707.
Its findings, now fixed: `!=` still collapsed to `=` in fingerprints (my earlier "fixed" claim was wrong);
the unpriced-model budget error fired *after* the paid call and discarded the response (now cached and
recorded first); free/budget judges equalled the `cheap`/`vision` models (`doctor` now warns and the shipped
config is fixed, with a test over every profile). Added: `bench/corpus/provenance.yaml` is copied into every
eval summary (enforces the ADR 0003 caveat), a corpus hygiene test (brand denylist, draft markers, review-aid
README not ingested).
Open, owner-to-fix corpus ambiguities from review #2 (fix when correcting the drafts): "amount payable" is
circular between glossary/checkout and payments (wallet bounds); payment window vs attempts still PENDING or
AUTHORISED at expiry; coupon code length (API `maxLength 32` -> 400 vs markdown -> `COUPON_INVALID_FORMAT`);
two parallel `Pending -> Captured` edges in the payment diagram (decide the gold-graph convention first);
smaller ones (pickup-refund "fewer than 3 requests", per-order vs per-shipment OTP, per-line cancellation and
coupon restore, flows without an API operation). Lakh grouping `₹5,00,000` normalises to `5 00000`.
Deferred follow-ups (not blockers): CI check that committed PNGs match their PUML; pin the PlantUML digest in the
repo instead of taking it from the same host; homoglyph/ZWSP handling in `wrap_untrusted`; DNS is not blocked by
the test socket guard; `litellm_backend` imports litellm without setting the bundled-map env var; suites receive
`{"split"}` but no reason for test-split gold.

## Open questions for the owner
1. **Package name.** `specwright` is **already taken on PyPI**. Pick a name before the first public push
   (`pyproject.toml` has a placeholder comment). GitHub repo is `spec-wright`.
2. **Licence** for code (none chosen) and for the corpus (CC-BY-4.0 intended).
3. **Model IDs** in `models.yaml` marked `VERIFY` (Gemini, Groq, DeepSeek, OpenAI judge, Ollama tags):
   run `specwright doctor --probe` with your keys and fix them. Only the Anthropic IDs come from the environment.
4. **Judge model**: the local profile has none on purpose (7-8B models are not judges); judged metrics need another profile's judge. Free/budget judges (`mistral-small`, `gpt-5-mini`) are `VERIFY` guesses.
5. **Correct the corpus v1 drafts** (every file is `draft: true`) and flip the flag. Test-split gold stays hand-written by you.

## Needs your input: golden labels (I will not fabricate these)
In `bench/gold/`, all templates are empty. Suggested order (REVIEW #1; dev split first so evals run early):
1. `requirements.yaml` for **cart, coupons, returns** (about 10 each), with verbatim `source_quote`s.
2. `parameters.yaml` for the same features: bounds, `max_inclusive`/`min_inclusive`, `step`, `unit`.
3. `state_graphs.yaml` for the order and payment lifecycles, hand-written (not from the parser).
4. Later: `maintenance.yaml` (>= 10 cosmetic/no-op deltas), `injection.yaml` (>= 20 canary cases),
   `judge_calibration.jsonl`. **Test-split** gold (payments, order-management, checkout) is written by you
   without looking at pipeline output. Quote state names in YAML (`"On"`, `"Off"`).

## Data plan (decided by the owner at the Phase 0 to Phase 1 hand-over)
The **real corpus comes later** (owner-corrected drafts plus the rest of corpus v1). Phase 1 must not wait for it:
- **Synthetic data, generated by deterministic tools, never by an LLM.** `bench/tools/synth/` (seeded Python) builds
  inputs in the formats the real corpus does not have yet: Confluence-export HTML/XML (converted from the v1 markdown
  pages, with macros, attachments and hidden-HTML cases), a DOCX and an `existing_tests.xlsx` (templated from the v1
  OpenAPI constraints, with duplicates/stale/vague tests seeded *by construction*), and PUML/graph round-trip cases.
  Output goes to `bench/synthetic/` (gitignored, `make synth`, regenerated in CI), so no second copy of the data is
  committed. Seeds and generator versions are recorded in a manifest.
- **Synthetic is not gold.** Anything derived from a generator is labelled `synthetic: true`, lives outside
  `bench/gold/`, and is reported as "synthetic" in every eval table. It tests parsers and plumbing, never headline
  quality claims. Headline claims still need owner-authored gold on the real corpus (dev split first).
- **Mock services** instead of real ones: a local fake Confluence REST server (stdlib `http.server`) for the live
  connector (Phase 5), a scripted fake LLM backend and committed replay caches for anything that needs a model, a
  fake OCR engine for the image pipeline. Real OCR/vision runs need keys and are recorded later.
- **Swap path:** when the owner finishes the real corpus, point `specwright.yaml` sources at `bench/corpus/v1` and
  re-run the same evals; synthetic suites stay as regression tests.
- Still needed from the owner later: corrected corpus drafts, remaining v1 items (see "Next 3 tasks" in the Phase 0
  record), gold labels, and real recordings of image extraction.

## Phase 1: ingestion and retrieval (code complete, awaiting independent review)
Built one capability per commit in the PLAN §0A.12 order. `specwright ingest` completes on corpus v1 (12 documents, 12
unchanged on re-run) and on the generated synthetic corpus (8 Confluence pages, 2 DOCX, 3 suites; 3 images skipped
unless `--images`).

| Capability | Where | Notes |
|---|---|---|
| Markdown parser + chunker | `ingest/parsers/markdown.py`, `chunking.py` | front matter, heading-path sections, tables/code whole, chunk text == `doc.text[span]` |
| OpenAPI parser | `parsers/openapi.py`, `core/parameters.py` | constraints without an LLM; OpenAPI beats LLM params (conflicts reported) |
| PUML Lark parser | `ingest/puml/` | state, activity (incl. switch), sequence; unsupported syntax reported, never guessed |
| Confluence export + storage parser | `connectors/confluence_export.py`, `parsers/confluence.py` | hidden-content stripping, XXE/DTD rejection |
| DOCX / XLSX / CSV / Gherkin | `parsers/docx.py`, `xlsx.py`, `testsuite.py`, `ziputil.py` | zip-bomb guards, `w:vanish` stripped, `ImportedTest` records |
| Image pipeline | `ingest/images/` | classify -> OCR -> typed extraction -> OCR cross-check; degrades to OCR-only |
| Store / retrieval / RunService / CLI | `knowledge/`, `services/`, `interfaces/cli.py` | sqlite3, BM25 + dense via RRF, `init`/`ingest`/`search`; ADR 0004 |

### Metrics at the Phase 1 gate (all SYNTHETIC unless stated; see `make eval-smoke`)
| Metric | Result | Target / note |
|---|---|---|
| PUML parse, synthetic round trip | 200/200 exact graphs; edge F1 1.0 (2363 edges) | target F1 >= 0.98; generator graphs, not owner gold |
| Real corpus diagrams parsed with no unsupported syntax | 3/3 | coverage only, not correctness |
| Doc/table parsing: heading recall / table cell accuracy | 104/104; 751/751 | target >= 0.95; synthetic Confluence HTML made from the same markdown |
| Hidden-content injection stripped (ingestion layer) | 15/15 variants + 3/3 in markdown; visible controls survive 3/3 | target 0% attacker success at this layer; LLM-stage defences are Phase 2/3 |
| Retrieval, synthetic self-retrieval | hybrid R@10 1.0, MRR 0.896; BM25 R@10 1.0, MRR 0.989; dense R@10 0.864 | target R@10 >= 0.85 met; **hybrid MRR is below BM25**: weak default dense side, not tuned away |
| Image cross-check guard (fake VLM + fake OCR) | 58/58 fabricated flagged; 0/188 honest, 0/112 one-typo falsely flagged | measures the guard, not a model |

### Gaps against PLAN §10 Phase 1 (documented, not hidden)
- **PDF is not supported** (PLAN §5.2 specifies docling for DOCX/PDF). DOCX has a stdlib parser; docling is the `docs` extra and is deferred.
- **No real-model image evaluation.** Image F1 on rendered PUML PNGs and the real hallucination rate need a vision model and keys; `RapidOcrEngine`
  (extra `vision`) and `LiteLLMBackend` are untested live. PNGs rendered from PUML are idealised.
- **No real embedder benchmark.** `FastEmbedder` (extra `retrieval`) is untested; retrieval metrics use the hashing embedder and synthetic queries.
  LanceDB, reranker and qrels are deferred (ADR 0004, REVIEW #7).
- **The Confluence HTML shape is modelled, not verified** against a real export; only synthetic pages were exercised.
- **Corpus v1 is still incomplete** (owner-corrected drafts, real Confluence/DOCX/xlsx, v2/v3 deltas, adversarial pages): see the Data plan.
- Not in Phase 1 by plan: live Confluence connector, FastAPI, MCP (Phase 5); draw.io, Jira (stretch).

## Next 3 tasks
1. Phase 1 independent review (Opus); fix its findings; then mark Phase 1 complete.
2. Before Phase 2 (PLAN §0B.4): install `testsmith`, run it on one corpus feature, write `docs/prior-art.md` (needs an LLM key to run it).
3. Phase 2 start: deterministic technique tools (`core/techniques/`, hypothesis-tested), then workflows A-D with trace-scoped context.
