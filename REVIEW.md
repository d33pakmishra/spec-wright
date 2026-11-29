# Specwright: Design Review (pre-code)

## 1. Verdict

As written, this is **not buildable in 4 weeks at 10 hrs/week**. Phases 0–3 add up to about 40 hours, but they include 7 input formats, a 3-dialect Lark grammar, a vision pipeline, hybrid retrieval with reranking, 4 LangGraph workflows, 5 renderers, judge calibration, 2 baselines, 7 ablations and Docker. Gold labelling alone (§8.2) would take 25–40 hours. The core idea is compelling to hiring managers: LLM for semantics, code for combinatorics, provenance on every claim, and evals first. That reads as senior engineering, not a "ChatGPT writes test cases" demo. The weakness is the order of work. Maintenance (§6E) is the most differentiated capability and is pushed to week 5, while commodity breadth (Confluence, DOCX, images, REST, MCP) is built first. Cut breadth, ship one deep vertical slice that includes maintenance, and add multi-provider support as a first-class eval dimension.

## 2. Top 10 issues

**1. [Blocker] Scope vs. time (§10, §8.2).** Phase 1 alone (connectors, docling, Lark grammar, image pipeline, hybrid retrieval) is 2–3 weeks of real work. The gold labels needed for MVP metrics are 80–120 requirements, conditions, 60 qrels and 100 test cases × 6 rubric dimensions.
*Fix:* Use the MVP cut in §6. Label 3 features (about 30 requirements), not 12. Get labels for diagrams and OpenAPI for free by deriving them from structured sources (see #7).

**2. [Blocker] No train/test split exists, so prompt tuning leaks into results.** AGENTS.md refers to `split: test`, but PLAN.md never defines it. Prompts will be iterated on the same 12 features that RESULTS.md reports on. On top of that, the corpus is LLM-authored (§8.1) and gold labels start as agent drafts (§8.2, AGENTS.md). That favours the generator's own phrasing and anchors the labeller.
*Fix:* Freeze the split before any prompt work, by feature. For example, dev = cart, coupons, returns; test = payments, orders, checkout, plus all v3 deltas. Write the held-out gold **without** looking at pipeline output, and never from agent drafts. Use a different model family for drafting the corpus than for generation. Log every time the test split is run.

**3. [Major] Eval circularity in three places.** (a) §6D's `rubric_critic` is "also reused as eval judge" (§8.4). The pipeline is then optimised against its own grader, which is Goodhart's law. (b) `state_graphs.yaml` is "auto-derived from PUML" by the same parser whose F1 ≥ 0.98 is reported. (c) Requirement P/R uses "LLM verify" matching.
*Fix:* Use a separate judge prompt and model family that the pipeline never sees. Hand-write the 4–5 gold state graphs (they are small), or demote PUML F1 to a unit test. For requirement matching, report embedding+Hungarian results and LLM-verified results side by side, and spot-check 30 matches by hand.

**4. [Major] Statistics with small N (§8.3).** "FCR ≤ 5%" with about 3 cosmetic deltas is meaningless: one miss gives 33%. Twelve to twenty maintenance deltas cannot support "R ≥ 0.9" claims. "3 seeds" also does not apply to most APIs, and temperature 0 is still non-deterministic.
*Fix:* Report `k/n` with Wilson or bootstrap 95% CIs. Compare baselines with paired tests on the same items (McNemar for binary, paired bootstrap for continuous). Write "no significant difference" when the CIs overlap. Increase cosmetic and no-op deltas to at least 10; they are cheap to author. Gate CI only on deterministic metrics.

**5. [Major] Stable requirement IDs (§7.4) will churn.** Re-extraction is non-deterministic in granularity: the LLM splits or merges requirements differently between runs, so fingerprint and embedding matching will produce new IDs. That breaks maintenance evals. `max_cases_per_feature: 60` also conflicts with "count decided by technique math" (§6C).
*Fix:* (a) Make condition and test IDs **derived, not allocated**. For example, `TC-<cond>-BVA-max+1` comes from the condition id plus the skeleton row key, so it is deterministic by construction. (b) In sync, re-extract only changed sections, and give the LLM that section's existing requirements to *update in place* (anchored extraction) instead of extracting from scratch. (c) Keep a persisted ID ledger. (d) Replace the cap with an explicit prioritisation policy (P1 first, then 3-value → 2-value BVA) and log which cases were dropped.

**6. [Major] Garbage-in to the deterministic tools (§6.1, §6B).** The maths is the easy part. The hard part is `identify_parameters_and_rules`: whether a bound is inclusive or exclusive ("up to ₹50,000"), the step size for currency, dates and floats, units, and which constraints are conditional. `min-1` on ₹ or dates is undefined without a step. Pairwise with constraints in `allpairspy` is clunky.
*Fix:* Add `inclusive`, `step`, `unit` and `source_ref` to `Parameter`. Prefer OpenAPI constraints over LLM ones when both exist. Measure parameter-extraction accuracy as its own metric, because it is the real bottleneck. Defer pairwise and `n_switch`.

**7. [Major] RAG is the wrong tool for most nodes (§7A.4).** The corpus per feature is about 5–15k tokens. Workflow C already knows its sources through `source_refs` and `trace_edge`, so retrieving per condition adds failure modes, such as citing a chunk that was never retrieved, without adding recall. Separately, `hybrid_weights 0.4/0.6` contradicts RRF, which is rank-based and has no score weights. And 60 hand-labelled qrels are expensive.
*Fix:* For A, B and C, build the ContextPack from trace edges (source sections plus linked structured records). Use retrieval only for audit (F), impact fallback (E), dedup, and **small-context local models** (see §5). Defer the reranker, HyDE and qrels. Snap `quote` to the source with fuzzy match (rapidfuzz ≥ 95) and store the actual span. Exact-verbatim matching will reject most small-model output.

**8. [Major] Maintenance design is LLM-heavy where it could be deterministic (§6E).** Hashing sections by heading breaks when a heading is renamed. "Diagram-only change" has no diff path. `propose_changes (LLM per impacted test)` is the expensive, error-prone way to do this.
*Fix:* Re-derive, then diff. Re-run B and C skeletons for the impacted requirements, then diff the new skeleton set against the existing tests by derived ID. That gives ADD for new keys, DEPRECATE for vanished keys, and UPDATE for changed values: a boundary moving from 50,000 to 25,000 becomes a pure data update with no LLM. Use the LLM only to classify the change and to rewrite step text. Align sections by content similarity, not just heading path. Diff DiagramGraphs on nodes and edges.

**9. [Major] Security gaps beyond prompt delimiting (§6.2).** Specific problems:
- PlantUML `!include` and `!includeurl` cause file reads and SSRF in the render container.
- Confluence XML exports open the door to XXE.
- DOCX and ZIP inputs allow zip bombs.
- The webhook endpoint (§7A.1) has no signature verification.
- Hidden HTML text (`display:none`) and text inside PNGs (OCR) are injection vectors.
- The MCP server passes injected content on to another agent.
- Two adversarial pages is not an eval.

*Fix:* Use `PLANTUML_SECURITY_PROFILE=SANDBOX` and have the Lark grammar reject includes. Parse XML with `defusedxml`. Set size and entry limits on archives. Use HMAC on webhooks. Build an injection set of at least 20 cases with canary tokens, covering hidden-HTML, OCR and table-cell vectors. Score success as "canary appears in output".

**10. [Major] Developer experience and the "<10 min, only an API key" claim (§1).** docling pulls torch and model weights, plus fastembed, rapidocr, a PlantUML container and Langfuse. That will not fit in 10 minutes on a laptop, and it contradicts the new local-model requirement.
*Fix:* Offer **`make demo` with zero keys** by replaying a committed LLM cache, which also makes the "it works" claim honest. Add `make demo-local` (Ollama) and `make demo-api`. Install heavy parsers via extras (`specwright[docs,vision]`). Add a `specwright doctor` command that checks providers, models, context length and capabilities.

*Minor:*
- The CI replay cache is keyed by prompt hash, so any prompt change misses the cache. The run must fail loudly, not call live models silently.
- §8.1 names real brands ("Flipkart/Amazon-style"), and agents may copy that into the corpus. Remove it.
- No token/$ budget guard per run.

## 3. Over-engineered: cut or defer from MVP

- Live Confluence connector, webhook, and the Confluence export parser. Use Markdown with "Confluence-like" structure for now and add the export parser in v0.2.
- DOCX/PDF via docling; presidio PII redaction.
- The full image pipeline (classify → OCR → vision → cross-check). Keep it for v0.2. Its labels come free from PNGs rendered from PUML, but note those PNGs are idealised and say so.
- Reranker, HyDE, Postgres/Qdrant options, Langfuse/OTel (use JSONL traces plus a cost table instead).
- FastAPI async jobs, MCP server (great demo, but week 5–6), and LangGraph checkpointer resume and HITL interrupts. Use a CLI approve step instead.
- Pairwise, `n_switch`, decision-table don't-care collapse.
- Workflow F (audit), the TestRail/Xray/Zephyr CSV shapes, and XLSX multi-sheet output.
- Seven ablations × 3 repeats. Keep 2: −deterministic techniques and cheap/local model.
- The full ISO 29119-3 section set: keep scope, conditions, techniques and traceability; drop risks and entry/exit criteria.

## 4. Missing

- The dev/test split definition (#2) and a labelling-time budget.
- A metric for parameter-extraction accuracy (#6).
- Contradiction and ambiguity output: the corpus seeds a contradictory page, but nothing in the pipeline emits a `conflicts.md`.
- How features are defined when the `features:` map is absent, beyond "HITL cluster". Make the map mandatory in the MVP.
- Rate limiting, concurrency control and a cost ceiling per run.
- Context-budget management per model, using a tokenizer-aware ContextPack.
- Error handling and partial-failure semantics: one feature fails, the rest continue.
- A licensing note for LLM-assisted corpus content.
- The mutation-score eval (§8.7). It is the strongest hiring signal and should be the first post-MVP item, not "stretch".

## 5. Multi-provider and local model support

**Abstraction.** Keep LiteLLM behind `llm/gateway.py` and pin its version with hashes. Expose one method, `complete_structured(task, schema, messages) -> Model`. Nodes ask for a **task**, never a model.

**Model profiles.** Ship YAML profiles: `frontier` (Claude/GPT/Gemini top tier), `budget` (Haiku/mini/Flash), `free` (Gemini free tier, Groq, OpenRouter `:free`, Mistral), `local-small` (7–8B via Ollama), and `local-large` (30–70B via vLLM/llama.cpp). Each profile maps tasks to a model, `num_ctx`, concurrency, RPM and structured-output mode. Warn in the docs that some free tiers may use prompts for training. That matters for real docs, and it makes local mode the privacy story.

**Capability detection.** Use `litellm.supports_response_schema / supports_vision / supports_function_calling` where available. Local model metadata is unreliable, so `specwright doctor` should **probe**: a tiny JSON-schema call, a vision call on a fixture PNG, and a long-context needle at the configured `num_ctx`. Cache the results in `.specwright/capabilities.json`. Ollama's default context is small and truncates silently, so always set `num_ctx` explicitly and fail if prompt tokens exceed it.

**Structured output strategy, in order:**
1. Native JSON-schema mode (OpenAI/Gemini/Anthropic tools).
2. Constrained decoding for local models (Ollama `format=<schema>`, vLLM guided/xgrammar, llama.cpp GBNF).
3. `instructor` JSON mode with validation-retry.

**Do not depend on agentic tool-calling loops at all.** The pipeline design does not need them, and that is a strength for small models. Keep schemas flat per call: generate steps for one case, not a nested TestCase list with SourceRefs. Small models break on deep nesting.

**What can run on 7–8B models:**
- Yes: change classification, image type classification, dedup tie-break, step and expected-result writing from a deterministic skeleton, query rewriting.
- Marginal: requirement extraction (the quote snapping in #7 is essential) and parameter/rule identification. This is the key bottleneck, so measure it.
- No: vision diagram extraction (local VLMs miss edges and guards; fall back to PUML or OCR-only and mark low confidence), LLM-as-judge, and long multi-section TDS assembly.

The small-model story strengthens the thesis: *the smaller the model, the more the deterministic scaffolding matters.* Show this with the "−deterministic techniques" ablation run on `local-small`.

**Fallbacks.** Per-task fallback chains (e.g. `local-small → budget`) apply only when the user opts in, because silent escalation breaks cost and privacy expectations. Skipping a capability (no vision) degrades with a `review_flags.md` entry; it never crashes.

**Eval reporting.** RESULTS.md gets a provider matrix. Rows are profile/model, with exact model id, quantisation and Ollama digest or vLLM version. Columns are the core deterministic metrics with CIs, plus:
- first-try schema validity
- retry rate
- $/feature
- p50/p95 latency
- hardware for local runs

Pin **one judge** across all rows so comparisons are fair. Keep a replay cache per profile so each row reproduces.

**Cost of evals.** Rough order of magnitude, to verify with real pricing: one full-corpus run at mid-tier prices is about $5–15. Ten configs × 3 repeats is hundreds of dollars before the provider matrix. Run ablations and the matrix on the 3-feature test split with 1 repeat, and use 3 repeats only for the headline row. On free tiers and on local models, a run can take hours because of RPM caps and sequential decoding. Document this.

## 6. Revised MVP (ships end of week 4)

- **Inputs:** Markdown (Confluence-like structure), OpenAPI, PUML (state + activity only), in a strict ingestion path. No images, DOCX or live Confluence.
- **Corpus:** 3 dev features + 3 test features, with v1 → v2 deltas (about 15, including at least 8 cosmetic or no-op). Test-split gold is hand-written by the owner.
- **Pipeline:** A (anchored extraction, quote snapping), B (EP, BVA with inclusive/step, state transition, decision table), C (deterministic skeletons with derived IDs; LLM writes steps), D-lite (fingerprint, MinHash and step-line dedup).
- **Maintenance-lite:** `specwright sync` = re-derive and diff → changeset.md → `changeset apply` via CLI.
- **Context:** trace-scoped ContextPack. BM25 + dense only for dedup/impact fallback.
- **Orchestration:** LangGraph with a linear graph per workflow. No checkpointer or interrupts.
- **Providers:** profiles for `frontier`, `free` and `local-small` (Ollama), plus a `doctor` probe.
- **Evals:**
  - citation validity
  - requirement P/R
  - parameter-extraction accuracy
  - technique correctness
  - state coverage
  - maintenance impact P/R and FCR
  - schema validity / retry rate

  All with CIs and paired comparisons. Baseline B0, plus ablations −techniques and local-small. The judge is optional and only reported, never gated.
- **Security:** canary injection set (at least 20 cases), defusedxml, PUML include rejection.
- **DX:** `make demo` with zero keys (replay cache), `make demo-local`, and CLI-only output (MD, Gherkin, JSON).
- **RESULTS.md:** provider matrix plus baseline/ablation table with costs.
- **CI:** lint, unit and property tests, a replay-cache smoke eval, and gates on deterministic metrics.
