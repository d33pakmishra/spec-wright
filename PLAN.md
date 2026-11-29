# Specwright — Agentic Test Design & Maintenance System

> **Implementation plan for a coding agent (Claude Code / Copilot).**
> Read this file fully before writing code. Work phase by phase. Each phase ends with acceptance criteria that must pass before moving on.
> `Specwright` is a placeholder name — check GitHub/PyPI availability and rename before the first public push.

---

## 0. One-paragraph pitch (README hero)

Specwright reads the messy reality of software documentation — Confluence pages, PRDs, PlantUML diagrams, PNG flowcharts and wireframes, OpenAPI specs, and an existing test suite — and produces a **Test Design Specification (TDS)**, **traceable test cases**, and **maintenance changesets** when the docs change. LLMs handle understanding; deterministic code handles combinatorics (boundary values, pairwise, state-transition coverage). Every claim in every test case cites its source. Every design decision is backed by an **eval suite with a public benchmark, baselines, and ablations**.

## 0A. Design review decisions (v1.1), which override conflicting text below

These were accepted from the pre-code review (`REVIEW.md`). Where a later section disagrees, **this section wins**. The agent should update the later section when implementing that area.

1. **Frozen dev/test split by feature, before any prompt work.** Dev: cart, coupons, returns. Test (held out): payments, order management, checkout + all v3 deltas. Test-split gold is hand-written by the owner without looking at pipeline output, and never from agent drafts. Every run on the test split is logged in `evals/test_split_log.jsonl`. The corpus is drafted with a different model family than the one used for generation.
2. **No eval circularity.** The eval judge is a separate prompt and model family that the pipeline never calls. The §6D critic is never reused as the judge. Gold state graphs are hand-written; PUML parse F1 is a unit test, not a headline metric. Requirement matching reports embedding+Hungarian and LLM-verified results side by side, plus a 30-item manual spot check.
3. **Statistics.** Report `k/n` with Wilson/bootstrap 95% CIs. Use paired tests vs. baselines (McNemar / paired bootstrap). Say "no significant difference" when CIs overlap. Include ≥ 10 cosmetic/no-op deltas. CI gates only on deterministic metrics.
4. **IDs are derived, not allocated.** Condition and test IDs come from parent ID + skeleton row key (e.g. `TC-COND-coupons-011-BVA-max+1`). Sync uses **anchored extraction**: changed sections plus their existing requirements go to the LLM to update in place. A persisted ID ledger is kept. The `max_cases` cap is replaced with an explicit prioritization policy, and dropped cases are logged.
5. **`Parameter` gets `inclusive`, `step`, `unit`, `source_ref`.** OpenAPI constraints take precedence over LLM-extracted ones. **Parameter-extraction accuracy** is a first-class metric, because it's the real bottleneck.
6. **Context is trace-scoped, not retrieved, for workflows A–C.** The ContextPack is built from source sections + trace edges + structured records. Hybrid retrieval (BM25 + dense, merged with **RRF; no score weights**) is used for dedup, impact fallback, audit, and small-context local models. Quotes are snapped to source with rapidfuzz ≥ 95 and the real span is stored.
7. **Maintenance = re-derive and diff.** Re-run B/C skeletons for impacted requirements and diff by derived ID: new key → ADD, vanished → DEPRECATE, changed value → UPDATE (a boundary change needs no LLM). The LLM only classifies the change and rewrites step text. Sections are aligned by content similarity, not only heading path. DiagramGraphs are diffed on nodes and edges.
8. **Security hardening.** PlantUML `SANDBOX` profile and the grammar rejects `!include*`. Parse XML with `defusedxml`. Archive size/entry limits. HMAC-verified webhooks. Strip hidden HTML. The injection eval has ≥ 20 canary-token cases (hidden HTML, OCR text in PNG, table cells, code blocks); success = canary appears in output. MCP outputs are tagged as untrusted.
9. **DX.** `make demo` works **with zero keys** by replaying a committed LLM cache. `make demo-local` (Ollama) and `make demo-api`. Heavy deps are extras: `specwright[docs,vision,api,mcp]`. On a cache miss in CI, fail loudly and never call live models silently. Per-run token/$ budget ceiling.
10. **Small additions.** Emit `conflicts.md` (contradictions/ambiguities found in sources). The `features:` map is mandatory in the MVP. Partial-failure semantics: one feature failing doesn't stop the others. Tokenizer-aware context budgets per model. The mutation-score eval (§8.7) is the **first post-MVP item**, not a stretch goal. Provider fallbacks are **opt-in only** (no silent escalation that changes cost or privacy).
11. **Local-model realism.** 7–8B models are used for classification, step writing from skeletons, and query rewriting. They're marginal for extraction (measured) and **not** used for vision diagram extraction or judging. Always set `num_ctx` explicitly and fail if a prompt exceeds it. Keep schemas flat per call. No agentic tool-calling loops are required anywhere in the pipeline.
12. **MVP scope: owner decision. Keep the original Phases 0–3 scope (§10)**, accepting a realistic **6–8 week** MVP instead of 4. Items 1–11 above still apply. Within each phase, build in this order: deterministic core → the formats the corpus needs most (MD, OpenAPI, PUML) → Confluence export → PNG. Maintenance stays in Phase 4. Write gold labels for the 3 dev features first so evals run early.


## 0B. Prior art & differentiation

Generating test cases from requirements with an LLM is **not new**. Specwright's claim is rigor: measurable coverage, proof that the tests work, and maintainability. Keep this section honest and current, and mirror it in the README under "Prior art".

### 0B.1 What already exists (surveyed Nov 2026; re-verify before launch)

| Category | Examples | What they do | Gap Specwright targets |
|---|---|---|---|
| Commercial test-management AI | BrowserStack Test Management AI (Jira/Confluence links), Atlassian Rovo agents | Generate cases from a ticket or page inside a TM tool | Closed, no published quality metrics; LLM decides boundaries/combinations |
| Atlassian Marketplace apps | AI Test Studio, AI Test Case Generator (Xray/Zephyr), Reqase, AI Test Copilot for Zephyr, AgileTest, QA-Genie | Jira-story → cases; some claim "rule-driven", some flag coverage gaps on requirement change | Single-source (Jira), no public evals, no diagram/OpenAPI structure |
| Open source | **testsmith** (`priyankshah217/testsmith`, PyPI `testsmith-ai`): text/docs/Confluence/Figma → cases, `--trace` source columns, Claude Code integration | Closest prior art | Check at build time: evals, deterministic techniques, maintenance, PUML, local-model profile |
| Research | GHL (Masuda et al., 2025: LLM selects test-design techniques, then generates per technique); RESTestBench (Apr 2026: REST tests from NL requirements, scored by mutation testing); "System test case design from SRS with ChatGPT" (2024); 2026 survey of NL-requirements→test generation | Methods + benchmarks | Mostly prompt-only, single-format, human-judged; no maintenance workflow |

### 0B.2 Differentiators (each must be backed by a RESULTS.md number, or it's marketing)

1. **Evals as the product:** a public benchmark with a frozen held-out split, baselines, ablations, CIs, and a calibrated judge (§0A, §8).
2. **LLM for semantics, code for combinatorics:** BVA/EP/decision-table/state-path generation is deterministic, and parameter-extraction accuracy is measured separately (§0A.5, §6.1).
3. **Maintenance as reviewable diffs:** re-derive and diff with derived IDs → ADD/UPDATE/DEPRECATE changesets, with false-change rate reported (§0A.7).
4. **Diagrams as structure:** PUML → state/activity graphs → measured state/transition coverage. PNG → graph with OCR cross-check.
5. **Runs anywhere:** frontier / budget / free / local profiles with a provider leaderboard. Agent-host mode via MCP (§3A).
6. **Security tested:** a canary-based prompt-injection eval (§0A.8).

### 0B.3 External comparisons (add to evals)

- **Baseline B2 — testsmith.** Run it on the ShopNova dev+test features with the same model where configurable. Score with the same deterministic metrics (coverage, technique correctness, citation validity, duplicates). Record its version and command line. Report fairly: note where it wins and any features it has that Specwright lacks.
- **External benchmark — RESTestBench.** In Phase 5 (or alongside the §8.7 mutation eval), run Specwright's API-test path on RESTestBench's services and requirements and report its mutation-based scores against the published results. A benchmark Specwright didn't design is the strongest credibility signal. Check its license and harness first. If it isn't practical, document why in an ADR.
- Optional: one Marketplace app's free tier on 1–2 features, for a qualitative comparison only (screenshots of outputs, never of their branding claims), if their terms allow.

### 0B.4 Rules for the agent
- Before Phase 2, install testsmith, run it on one corpus feature, and write `docs/prior-art.md` with what it does well. Borrow ideas only with credit (respect its license), and don't copy code.
- Never claim "first" or "only" anywhere. Phrase differentiators as measured results.


## 1. Goals, non-goals, success criteria

### Goals
1. **Ingest** heterogeneous sources into one normalized, provenance-tracked corpus: Markdown, HTML/Confluence (live API + offline export), DOCX/PDF, PNG/JPG (diagrams, wireframes, screenshots), PlantUML (`.puml`), OpenAPI (`.yaml/.json`), existing tests (CSV/XLSX/Gherkin).
2. **Generate a TDS** (ISO/IEC/IEEE 29119-3 style): features in scope, test conditions, chosen techniques, coverage targets, risks.
3. **Generate test cases** from the TDS using explicit test-design techniques: equivalence partitioning (EP), boundary value analysis (BVA), decision tables, state transition, pairwise, error guessing.
4. **Maintain** the suite: detect doc changes, run impact analysis through a traceability graph, propose a reviewable changeset (ADD / UPDATE / DEPRECATE), never silently rewrite.
5. **Audit** an existing suite: coverage gaps, duplicates, stale tests.
6. **Prove quality** with a reproducible eval suite runnable in CI.

### Non-goals (v1)
- Executing UI tests or generating Playwright/Selenium code (separate project already exists).
- A full web UI. CLI + API + MCP server is enough; a thin viewer is a stretch goal.
- Multi-tenant auth.

### Success criteria (what makes this portfolio-grade)
- `docker compose up` + `make demo` works on a fresh machine in < 10 min with only an LLM API key.
- `make eval` reproduces the numbers in `RESULTS.md`.
- RESULTS.md shows **agentic pipeline vs. single-prompt baseline** and **ablations**, with cost and latency.
- LLM-judge metrics are **calibrated against human labels** (agreement reported).
- CI blocks PRs that regress core metrics beyond thresholds.

## 2. Guiding design principles

1. **Evals first.** The benchmark corpus and golden labels exist before the generator does.
2. **LLM for semantics, code for combinatorics.** The LLM identifies parameters, partitions, states, and rules. Deterministic Python computes boundaries, pairwise sets, and transition paths. Coverage becomes measurable, not vibes.
3. **Provenance everywhere.** Every requirement, test condition, step, and expected result carries `source_refs` (doc id, version, section, char span / diagram element id).
4. **Canonical schema, many renderers.** One Pydantic model; Markdown / Gherkin / XLSX / CSV (TestRail, Xray, Zephyr import shapes) are views.
5. **Human-in-the-loop for change.** Maintenance produces changesets like PRs; `apply` is explicit.
6. **Untrusted input.** Document content is data, never instructions (prompt-injection defense is tested).
7. **Local-first, zero-infra default.** SQLite + embedded vector store; optional Postgres/Qdrant via config.
8. **Provider-agnostic, local-capable.** All model calls go through one gateway (LiteLLM) with task-class profiles, capability detection, and fallbacks (§3A). Runs on free tiers and fully offline.

## 3. Architecture

```
                ┌──────────────── Sources ────────────────┐
                │ Confluence API/export · MD · DOCX/PDF   │
                │ PNG/JPG · PUML · OpenAPI · CSV/XLSX/feat│
                └───────────────────┬─────────────────────┘
                                    ▼
  ┌──────────────────────── Ingestion layer ───────────────────────────┐
  │ Connectors → Parsers (per format) → Normalizer → Chunker           │
  │ Image pipeline: classify → OCR + vision-LLM → structured JSON      │
  │ PUML: deterministic grammar parser → diagram graph (+LLM fallback) │
  │ Output: Artifact / Section / Chunk / DiagramGraph, content hashes  │
  └───────────────────────────────┬────────────────────────────────────┘
                                  ▼
  ┌──────────────────────── Knowledge layer ───────────────────────────┐
  │ Metadata + traceability graph (SQLite/SQLModel)                    │
  │ Hybrid retrieval: BM25 + dense vectors (LanceDB) + RRF + reranker  │
  │ Requirement store (atomic REQ-xxx with acceptance criteria)        │
  └───────────────────────────────┬────────────────────────────────────┘
                                  ▼
  ┌──────────────────── Agent layer (LangGraph) ───────────────────────┐
  │ Workflows:                                                         │
  │  A. extract_requirements   B. design_tds   C. generate_tests       │
  │  D. review_and_dedup       E. sync_and_maintain   F. audit_suite   │
  │ Deterministic tools: bva(), ep(), pairwise(), decision_table(),    │
  │   state_paths(), dedup(), schema_validate(), coverage_matrix()     │
  └───────────────────────────────┬────────────────────────────────────┘
                                  ▼
  ┌──────────────────────── Delivery layer ────────────────────────────┐
  │ Renderers: MD · Gherkin · XLSX · CSV(TestRail/Xray/Zephyr) · JSON  │
  │ Interfaces: CLI (Typer) · REST (FastAPI) · MCP server              │
  │ Changesets: diff view, approve/apply                               │
  └────────────────────────────────────────────────────────────────────┘
     Cross-cutting: config (YAML), tracing (OpenTelemetry → Langfuse/Phoenix),
     cost/token accounting, LLM response cache, prompt versioning
```

### 3.1 Tech stack (default choices — agent should not substitute without noting why in `docs/adr/`)

| Concern | Choice | Why |
|---|---|---|
| Language | Python 3.12, `uv` | Ecosystem, speed |
| Models/schemas | Pydantic v2 | Structured output + validation |
| Orchestration | LangGraph | Stateful graphs, checkpoints, HITL interrupts |
| LLM gateway | LiteLLM | Provider-agnostic, cost tracking |
| Structured output | Native JSON-schema / tool calling; `instructor` as fallback | Reliability |
| Metadata DB | SQLite via SQLModel (Postgres optional) | Zero infra |
| Vectors | LanceDB embedded (Qdrant optional) | Zero infra |
| Lexical | `bm25s` | Fast, pure Python |
| Embeddings | `bge-small-en-v1.5` local via fastembed (API embeddings optional) | Free CI |
| Reranker | `bge-reranker-base` or ms-marco cross-encoder (optional flag) | Precision |
| Doc parsing | `docling` (PDF/DOCX/HTML), `markdownify`, `pymupdf` fallback | Tables/layout |
| OCR | `rapidocr-onnxruntime` | No system deps |
| PUML | Own Lark grammar for sequence/state/activity subsets | Deterministic ground truth |
| OpenAPI | `openapi-core` / `prance` | Param + schema extraction |
| Combinatorics | `allpairspy`, own BVA/EP/state-path code | Deterministic |
| Dedup | Embedding cosine + `datasketch` MinHash | Cheap, explainable |
| CLI / API | Typer, FastAPI | Standard |
| MCP | official `mcp` Python SDK | Plugs into Claude/Copilot |
| Tracing | OpenTelemetry + Langfuse (self-host, optional) | Debuggable runs |
| Tests | pytest, hypothesis, syrupy (snapshots) | Quality |
| Lint/type | ruff, mypy (strict on `core/`) | Hygiene |

## 3A. Model providers: cloud, free tier, local, and agent hosts

Goal: anyone can run Specwright, whether on $0 with free tiers, cheaply, on a laptop GPU, or fully offline. Provider choice is **config only**, with no code changes.

### 3A.1 Provider matrix (verify limits at build time; free tiers change often)

| Tier | Providers (via LiteLLM) | Notes |
|---|---|---|
| Frontier / paid | Anthropic, OpenAI, Google Gemini (paid), Azure OpenAI / AI Foundry, AWS Bedrock, Google Vertex AI, Mistral | Best quality; used for "reference" eval rows |
| Low-cost APIs | DeepSeek, Together, Fireworks, OpenRouter (paid models), Mistral small | Default "budget" profile |
| Free tiers | Google AI Studio (Gemini Flash / Flash-Lite), Groq, Cerebras, OpenRouter `:free` models, Mistral free mode, Cloudflare Workers AI, SambaNova, NVIDIA NIM trial | Rate-limited; may train on prompts (README must warn: **never use free tiers with confidential docs**) |
| Local | Ollama, vLLM, LM Studio, llama.cpp server, HF TGI / SGLang (all OpenAI-compatible) | Fully offline; privacy mode |
| Agent hosts | Claude Code, GitHub Copilot (agent mode), OpenAI Codex, Cursor, Claude Desktop, Gemini CLI | They **drive** Specwright via MCP and are not called as LLM backends (see 3A.5) |

**Not supported:** GitHub Models, which was retired on 30 Jul 2026. Do not add it. Do not proxy consumer chat subscriptions (Claude/ChatGPT/Copilot plans) as APIs.

### 3A.2 Model profiles (task → model routing)

Every LLM node declares a **task class**. Profiles map task classes to models:

| Task class | Used by | Min capability |
|---|---|---|
| `extract` | requirement extraction, parameter/rule identification | JSON-schema output, 32k ctx |
| `generate` | step/expected-result writing | JSON-schema output |
| `vision` | image extraction | image input + JSON |
| `critic` | rubric review, change classification | JSON |
| `judge` | eval judging only | JSON; different family from `generate` |
| `cheap` | classification, query rewriting, tie-breaks | any |
| `embed` | embeddings | local fastembed by default |

```yaml
profiles:
  frontier: {default: anthropic/claude-sonnet-x, vision: anthropic/claude-sonnet-x, judge: openai/gpt-x-mini, cheap: anthropic/claude-haiku-x}
  budget:   {default: deepseek/deepseek-chat, vision: gemini/gemini-flash-x, judge: gemini/gemini-flash-x, cheap: groq/llama-x}
  free:     {default: gemini/gemini-flash-x, vision: gemini/gemini-flash-x, cheap: groq/gpt-oss-x, fallbacks: [cerebras/..., openrouter/...:free]}
  local:    {default: ollama/qwen-x-14b, vision: ollama/qwen-vl-x, cheap: ollama/qwen-x-3b, judge: ollama/...}   # or vllm/...
active_profile: free
```
`specwright doctor` checks keys, pings each configured model, and prints a capability table.

### 3A.3 Capability detection & graceful degradation
- `ModelCapabilities` per model: `json_schema | tool_calling | json_mode_only | none`, `vision`, `context_window`, `max_output`, `rpm/rpd` limits. Seeded from LiteLLM model info, overridable in `models.yaml`, verified by `doctor` with a probe call.
- Structured-output strategy ladder: native JSON-schema → tool-calling → JSON mode + Pydantic validation + repair retry → grammar-constrained decoding (Ollama `format=<schema>`, vLLM guided decoding / xgrammar, llama.cpp GBNF).
- No vision model available → image pipeline falls back to **OCR-only** (labels without edges), marks `confidence` low, and the run manifest records the degradation. PUML is unaffected.
- Small context → `ContextPack` budgets shrink automatically (fewer chunks, shorter quotes); extraction runs per section.
- Rate limits → client-side token bucket per provider, exponential backoff, ordered **fallback chain** (LiteLLM router). Free profile defaults to low concurrency.
- Small local models: generation runs **per test condition** (one small prompt each) rather than per feature, because 7–14B models are far more reliable on narrow tasks. The deterministic skeleton-first design (§6 C) is what makes small models viable.

### 3A.4 Evals per provider
- Every eval result is keyed by `(profile, model_ids, prompt_versions)`.
- RESULTS.md includes a **provider leaderboard**: frontier vs. budget vs. free vs. local (e.g., a 14B and a 32B model on Ollama/vLLM). Columns are core quality metrics, $ per feature, latency, and schema-repair rate.
- The judge is fixed to one model across leaderboard rows so scores are comparable. Judge results are reported separately, along with its calibration.
- The CI smoke eval uses the replay cache, so it needs no provider. A nightly matrix job (optional) runs the free and local profiles. Local runs use a small Ollama model in a GitHub Actions service container.

### 3A.5 Agent-host mode (Claude Code, Copilot, Codex, Cursor…)
- The MCP server (§7.3) exposes Specwright's tools so the host's agent orchestrates and **the host's own model does the reasoning**. This lets users with a Copilot/Claude/ChatGPT subscription use it without separate API keys, in a supported way.
- Two MCP tool styles:
  1. **Full-pipeline tools** (`generate_tests_for_feature` …) that use Specwright's configured models.
  2. **Model-free tools**: `search_docs`, `get_requirements`, `get_diagram_graph`, `compute_bva`, `compute_pairwise`, `state_paths`, `validate_testcases`, `save_testcases`, `coverage_report`. These need **no LLM key**, so the host model writes the content while Specwright supplies retrieval, deterministic test-design math, validation, and persistence.
- Optionally use MCP *sampling* (server asks host's model to complete) where the host supports it; capability-check and fall back to style 2.
- Ship ready-made configs: `.mcp.json` (Claude Code), `.vscode/mcp.json` (Copilot), Codex `config.toml` snippet, and a `prompts/agent-host/*.md` playbook per host.
- Add an eval row "agent-host (model-free tools)" run through a scripted host where feasible. It's a nice comparison: same deterministic tools, different orchestrator.


## 4. Canonical data model (`src/specwright/core/models.py`)

Sketches — implement with full typing, docstrings, and JSON-schema export.

```python
class SourceRef(BaseModel):
    artifact_id: str          # stable id, e.g. "confluence:12345" or "file:docs/prd.md"
    artifact_version: str     # Confluence version no. or content hash
    section_id: str | None    # heading path slug
    span: tuple[int, int] | None   # char offsets in normalized text
    element_id: str | None    # diagram node/edge id, OpenAPI operationId, table cell
    quote: str | None         # ≤ 200 chars supporting text (for citation checks)

class Artifact(BaseModel):
    id: str; kind: Literal["confluence","markdown","docx","pdf","image","puml","openapi","testsuite"]
    title: str; uri: str; version: str; content_hash: str
    fetched_at: datetime; metadata: dict

class Chunk(BaseModel):
    id: str; artifact_id: str; section_path: list[str]
    text: str; modality: Literal["text","table","diagram","image_desc","api_op","test"]
    content_hash: str; source_ref: SourceRef

class DiagramGraph(BaseModel):
    artifact_id: str; diagram_type: Literal["sequence","state","activity","flowchart","er","wireframe","other"]
    nodes: list[DiagramNode]; edges: list[DiagramEdge]   # edges carry label/guard/action
    extraction_method: Literal["puml_parser","vision_llm","vision_llm+ocr"]; confidence: float

class Requirement(BaseModel):
    id: str                   # REQ-<area>-<nnn>, stable across runs (see §7.4)
    statement: str; type: Literal["functional","nonfunctional","business_rule","constraint"]
    acceptance_criteria: list[str]; priority: Literal["P1","P2","P3"] | None
    source_refs: list[SourceRef]; fingerprint: str

class TestCondition(BaseModel):
    id: str; requirement_ids: list[str]; description: str
    technique: Literal["EP","BVA","decision_table","state_transition","pairwise","error_guessing","use_case"]
    parameters: list[Parameter] = []   # name, type, partitions, boundaries
    source_refs: list[SourceRef]

class TestDesignSpec(BaseModel):     # the TDS
    id: str; title: str; scope: list[str]; out_of_scope: list[str]
    features: list[FeatureSection]   # each: requirements, conditions, techniques, coverage target
    approach: str; risks: list[Risk]; entry_exit_criteria: list[str]
    traceability: list[tuple[str, str]]   # (REQ, COND)
    generated: Provenance

class TestStep(BaseModel):
    action: str; expected: str; data: dict | None; source_refs: list[SourceRef]

class TestCase(BaseModel):
    id: str; title: str; objective: str
    requirement_ids: list[str]; condition_ids: list[str]
    technique: str; type: Literal["positive","negative","boundary","state","integration"]
    priority: Literal["P1","P2","P3"]; preconditions: list[str]
    steps: list[TestStep]; test_data: dict; tags: list[str]
    status: Literal["draft","approved","deprecated"]; version: int
    fingerprint: str          # normalized-content hash for dedup + change detection
    generated: Provenance     # run_id, model, prompt_version, timestamp

class Change(BaseModel):
    action: Literal["ADD","UPDATE","DEPRECATE","NO_CHANGE"]
    test_id: str | None; before: TestCase | None; after: TestCase | None
    rationale: str; triggered_by: list[SourceRef]; confidence: float

class Changeset(BaseModel):
    id: str; base_snapshot: str; doc_deltas: list[DocDelta]; changes: list[Change]
    status: Literal["proposed","approved","applied","rejected"]
```

Traceability graph edges (SQLite table `trace_edge(src_type, src_id, dst_type, dst_id, kind)`):
`chunk → requirement (derived_from)`, `requirement → condition (covered_by)`, `condition → testcase (realized_by)`, `diagram_element → condition (derived_from)`, `testcase → testcase (duplicate_of)`.

## 5. Ingestion layer

### 5.1 Connectors (`ingest/connectors/`)
- `LocalFolderConnector` — globs, respects `.specwrightignore`.
- `ConfluenceConnector` — `atlassian-python-api`; space/page-tree/label filters; pulls storage-format body, version number, attachments (PNG, PUML, draw.io). Supports Cloud (token) and DC (PAT).
- `ConfluenceExportConnector` — offline HTML/XML space export (so the demo and evals never need a live Confluence).
- `OpenAPIConnector`, `TestSuiteConnector` (CSV/XLSX with a column-mapping config; `.feature` files).
- Stretch: `JiraConnector` (stories + AC), `GitConnector` (docs in repo).

All connectors return `RawDocument(uri, bytes, mime, version, metadata)`. Incremental mode compares `version`/`content_hash` against the store.

### 5.2 Parsers (`ingest/parsers/`) — one per format, registry by mime/extension
- **HTML/Confluence:** convert storage format → Markdown, preserve heading hierarchy, tables (as Markdown tables + structured rows), code blocks, status macros, expand macros, attachment references (link image chunks to the section where they appear).
- **DOCX/PDF:** docling; keep tables structured; extract embedded images into the image pipeline.
- **PUML:** Lark grammar supporting the common subset:
  - sequence: participants/actors, messages (`->`, `-->`, `->>`), `alt/else/opt/loop` groups, notes
  - state: states, `[*]`, transitions with `event [guard] / action`, composite states
  - activity (new syntax): actions, `if/elseif/else`, `while`, `fork`, swimlanes
  - unsupported constructs → LLM fallback with `extraction_method="vision_llm"`-style flag and lower confidence. Log unsupported syntax for grammar improvement.
- **Images:** pipeline in §5.3.
- **OpenAPI:** one chunk per operation: method, path, params with types/enums/min/max/pattern, request/response schemas, error codes. These constraints feed BVA/EP directly (no LLM needed).
- **Existing tests:** map to `TestCase` with `generated.model="imported"`; link to requirements later via audit workflow.

### 5.3 Image pipeline (`ingest/images/`)
1. **Classify** (cheap vision call or small classifier): `flowchart | sequence | state | er | wireframe | screenshot | table | photo | other`.
2. **OCR** with rapidocr → text boxes with coordinates.
3. **Vision-LLM structured extraction** with a type-specific JSON schema (e.g., flowchart → nodes/edges/decisions; wireframe → screens, fields, buttons, validation hints; table → rows).
4. **Cross-check:** every node label from the LLM should fuzzy-match an OCR span; unmatched labels lower confidence and are flagged (hallucination guard).
5. Emit `DiagramGraph` (for diagrams) and an `image_desc` chunk (natural-language rendering for retrieval), both linked to the parent section.

### 5.4 Chunking & indexing
- Structure-aware: split by heading path, keep tables and diagram descriptions intact, target 300–800 tokens, 10% overlap only for prose.
- Each chunk stores `section_path` as prefix text for embedding ("PRD > Returns > Refund rules: ...").
- Index: BM25 + dense; retrieval = Reciprocal Rank Fusion, optional cross-encoder rerank, optional metadata filters (artifact kind, feature tag).

## 6. Agent layer (LangGraph)

All workflows share a `RunContext` (config, run_id, tracer, LLM gateway, store). Each LLM node: versioned prompt file in `prompts/<node>/v<N>.md`, Pydantic output schema, retry-with-validation-error-feedback (max 2), token/cost recorded.

### A. `extract_requirements`
`select_sections → extract_atomic_requirements (per section, parallel) → merge_and_dedupe → assign_stable_ids → link_sources`
- Atomic = one testable behavior. Each must have ≥1 `source_ref` with a `quote` that appears verbatim (post-normalization) in the chunk — enforce in code, drop or flag violators.
- Diagrams contribute requirements too (e.g., each state transition = an implicit behavior).

### B. `design_tds`
`group_into_features → for each feature: identify_parameters_and_rules (LLM) → select_techniques (LLM + rules) → compute_conditions (deterministic tools) → risk_assessment (LLM) → assemble_tds`
- Technique selection rules (encode in code, LLM can add but not remove): numeric/range params → BVA+EP; ≥3 interacting boolean/enum params → decision table or pairwise; DiagramGraph of type state → state transition (all-transitions coverage target); API op → EP on each param + error codes.
- TDS rendered as Markdown with a traceability matrix.

### C. `generate_tests`
`plan_cases_from_conditions (deterministic skeletons: one per boundary/partition/path/pairwise row) → flesh_out_steps (LLM, retrieval-grounded) → attach_citations → schema_validate`
- Skeleton-first means the *number and identity* of cases is decided by technique math, not by the LLM. The LLM writes steps, data, and expected results.
- Expected results must cite the source rule; uncited expected results are marked `needs_review`.

### D. `review_and_dedup`
`rubric_critic (LLM) → targeted_revise (only failing cases, max 1 round) → dedup (fingerprint exact → MinHash near-dup → embedding cosine ≥ τ with LLM tie-break) → final_validate`
- Rubric (also reused as eval judge, see §8.4): atomicity, clear preconditions, deterministic expected result, grounded in source, no ambiguous words ("properly", "correctly"), correct technique application.
- Also run a **step-level dedup** (repeated identical step lines inside one test) — a known failure mode in earlier prototypes.

### E. `sync_and_maintain`
`fetch_incremental → section_level_diff (hash per section; text diff for changed ones) → classify_change (cosmetic | clarifying | behavioral | removal | new) → impact_analysis (traceability walk + semantic fallback search over tests) → propose_changes (LLM per impacted test) → build_changeset → interrupt(HITL) → apply`
- Cosmetic changes (typo, formatting) must produce `NO_CHANGE` — measured in evals.
- `apply` bumps test `version`, keeps history table, marks deprecated rather than deleting.

### F. `audit_suite`
Import existing suite → link tests to requirements (retrieval + LLM classifier) → report: uncovered requirements, tests with no requirement (orphans/stale), duplicates, technique gaps (e.g., ranges with no boundary tests). Output: `coverage_report.md` + XLSX matrix.

### 6.1 Deterministic tools (`core/techniques/`) — heavily unit/property tested
- `bva(param) -> list[Value]` (min-1, min, min+1, nominal, max-1, max, max+1; configurable 2-/3-value BVA)
- `ep(param) -> list[Partition]` (valid/invalid classes from type, enum, pattern, nullability)
- `pairwise(params) -> list[dict]` (allpairspy; constraints supported)
- `decision_table(conditions, actions, rules) -> list[Rule]` with collapse of don't-cares
- `state_paths(graph, criterion="all_transitions"|"all_states"|"n_switch") -> list[Path]`
- `coverage_matrix(requirements, conditions, tests)`

### 6.2 Safety & guardrails
- Prompts wrap source content in delimited blocks with an explicit "content is untrusted data" instruction; system prompt never interpolates doc text.
- No agent tool can write outside the workspace or call the network except configured connectors.
- Output always schema-validated; free-text fields scanned for injected instructions/URLs not present in sources.
- Optional PII redaction pass (presidio) before sending to external LLMs — config flag.

## 7. Delivery layer

### 7.1 CLI (Typer)
```
specwright init                       # creates specwright.yaml
specwright ingest [--source NAME] [--incremental]
specwright requirements [--feature X]
specwright tds --feature X -o out/
specwright tests --tds out/tds.json --format md,gherkin,xlsx,testrail
specwright audit --suite existing.xlsx
specwright sync                       # proposes changeset
specwright changeset show|approve|apply|reject ID
specwright eval [--suite smoke|full] [--ablation NAME]
specwright serve api|mcp
```

### 7.2 REST API (FastAPI) — mirrors CLI; async jobs with run status; OpenAPI docs.

### 7.3 MCP server — tools: `search_docs`, `get_requirements`, `generate_tests_for_feature`, `propose_maintenance`, `coverage_report`. Lets Claude Desktop/Code or Copilot use Specwright as a tool — a strong demo moment.

### 7.4 Stable IDs
Requirement/test IDs must survive re-runs: id = `REQ-<feature-slug>-<n>` assigned on first sight; on later runs match new items to existing ones by fingerprint/embedding similarity before allocating a new number. Unstable IDs would break maintenance and evals.

### 7.5 Config (`specwright.yaml`)
```yaml
project: shopnova-demo
sources:
  - {type: confluence_export, path: bench/corpus/v1/confluence}
  - {type: folder, path: bench/corpus/v1/files, include: ["**/*.md","**/*.puml","**/*.png","**/*.yaml"]}
  - {type: testsuite, path: bench/corpus/v1/existing_tests.xlsx, mapping: mappings/xray.yaml}
active_profile: free                      # frontier | budget | free | local (see §3A.2)
profiles_file: models.yaml
retrieval: {k: 12, fusion: rrf, rrf_k: 60, rerank: false}   # used for dedup/impact/audit/local (§0A.6)
generation: {techniques: [EP, BVA, decision_table, state_transition, pairwise], max_cases_per_feature: 60}
output: {formats: [md, gherkin, xlsx], dir: out/}
privacy: {redact_pii: false}
cache: {llm: true, dir: .cache/llm}
```

## 7A. End-to-end flows: triggers, inputs, RAG, outputs

### 7A.1 Triggers — who starts a run and how

| Trigger | Entry point | Typical use | Runs |
|---|---|---|---|
| Developer / QA on laptop | `specwright <cmd>` CLI | Generate TDS + tests for a feature | A→B→C→D |
| Service call | `POST /v1/runs` (FastAPI, async job) | CI tools, internal portals | any workflow |
| AI assistant | MCP tool call from Claude / Copilot | "Write tests for coupon stacking" in chat | A→B→C→D (or subset) |
| Doc change (push) | `POST /v1/webhooks/confluence` (page_updated / page_created / attachment_added) | Keep suite in sync | E (sync) |
| Doc change (pull) | `specwright sync` on cron / GitHub Action schedule | No webhook access | E (sync) |
| Repo change | GitHub Action on PR touching `docs/**` or `openapi/**` | Docs-as-code teams | E → opens PR with changeset |
| Suite health check | `specwright audit` (manual or weekly cron) | Find gaps, dups, stale tests | F |

All triggers create the same `RunRequest` and go through one `RunService.start(request)` → LangGraph graph with a SQLite checkpointer. So CLI, API, MCP and webhook behave identically, runs are resumable, and every run gets a `run_id` and trace.

### 7A.2 Input contract

Two inputs: **project config** (`specwright.yaml`, §7.5 — where sources live, models, output formats) and a **run request** (what to do now).

```python
class RunRequest(BaseModel):
    workflow: Literal["generate","sync","audit","ingest"]
    scope: Scope                      # what to work on
    options: RunOptions = RunOptions()

class Scope(BaseModel):
    features: list[str] = []          # e.g. ["coupons", "returns"]; empty = all
    artifact_ids: list[str] = []      # specific pages/files, e.g. ["confluence:98765"]
    requirement_ids: list[str] = []   # regenerate only these
    query: str | None = None          # free text: "coupon stacking on sale days"

class RunOptions(BaseModel):
    techniques: list[str] | None = None        # override config
    formats: list[str] = ["md","json"]
    max_cases: int = 60
    include_existing_suite: bool = True        # avoid duplicating imported tests
    require_approval: bool = True              # HITL interrupt before writing/applying
    dry_run: bool = False
```

Examples:
```bash
specwright generate --feature coupons --format md,gherkin,xlsx
specwright generate --query "refund to wallet vs source" --max-cases 20
specwright generate --artifact confluence:98765            # one page
specwright sync --since 2026-12-01                          # proposes changeset
curl -X POST localhost:8000/v1/runs -d '{"workflow":"generate","scope":{"features":["returns"]}}'
```
Feature names come from a `features:` map in config (feature → Confluence labels / page-tree roots / file globs). If absent, workflow A clusters requirements into features and asks for confirmation (HITL) on first run.

### 7A.3 Ingestion → vector store (indexing path)

Runs on `specwright ingest`, automatically before `generate` if the index is stale, and incrementally inside `sync`.

```
Source ─► Connector.fetch() ─► RawDocument(bytes, mime, version)
        ─► skip if (artifact_id, content_hash) unchanged
        ─► Parser (by type) ─► Sections (heading path) + Tables + Images + Diagrams
             · PNG/JPG ─► classify ─► OCR ─► vision LLM (typed JSON) ─► cross-check ─► DiagramGraph + image_desc text
             · PUML    ─► Lark parser ─► DiagramGraph + generated text description
             · OpenAPI ─► one record per operation (params, constraints, errors)
        ─► Chunker (structure-aware, 300–800 tokens, tables/diagrams kept whole)
        ─► Enrich chunk: section_path prefix, feature tags, modality, source_ref, content_hash
        ─► Write:
             SQLite  : artifact, section, chunk, diagram_graph, trace_edge, ingest_log
             LanceDB : chunk_id, vector(bge-small, 384d), text, metadata (feature, modality, artifact_kind, version)
             BM25    : bm25s index over chunk text (rebuilt per ingest; small corpus)
```

Rules:
- **Vector store holds only retrievable text** (prose chunks, table text, image/diagram descriptions, API-op summaries, existing test cases). Structured objects (DiagramGraph, OpenAPI constraints) stay in SQLite and are fetched by id — they feed deterministic tools, not embeddings.
- **Upsert by `chunk_id`; delete chunks of superseded versions**, but keep version history in SQLite for diffs.
- **Embedding model + version is stored in index metadata;** changing it forces re-index (guarded).
- Existing test cases are indexed in a separate LanceDB table `tests` (used for dedup and impact search, never as source of truth for behavior).

### 7A.4 Retrieval (query path) — used inside workflows, not just by the user

```
Node needs context (e.g. "flesh out steps for COND-coupons-014")
  ─► QueryBuilder: build 2–4 queries from the node's state
        (requirement statement, acceptance criteria, parameter names, feature name;
         optional HyDE-style rewrite for vague user queries)
  ─► Metadata pre-filter: feature tag, artifact version = latest, modality if needed
  ─► BM25 top-30  +  dense top-30  ─► Reciprocal Rank Fusion
  ─► Cross-encoder rerank (optional) ─► top-k (default 8–12)
  ─► Expand: add parent section header + linked diagram/API records via trace_edge
  ─► ContextPack(chunks[], structured_refs[], token_budget) ─► LLM node
```

Per workflow:
- **A extract_requirements:** iterates over sections directly (no retrieval — needs full coverage, not top-k).
- **B design_tds:** retrieval per feature to collect rules, constraints, related diagrams.
- **C generate_tests:** retrieval per test condition; must cite only chunks in its ContextPack (citation check enforces this).
- **D review/dedup:** vector search over `tests` table for near-duplicates.
- **E sync:** trace_edge walk first; vector search over `tests` as fallback for tests with weak traceability.
- **F audit:** each existing test → retrieve candidate requirements → LLM classifies link.

### 7A.5 Generate flow, end to end

```
RunRequest(generate, features=[coupons])
 1. Ensure index fresh (incremental ingest)
 2. A: extract requirements for coupon sections ─► REQ-coupons-001..N (stable IDs, cited)
 3. B: parameters/rules/states ─► technique selection ─► deterministic tools ─► TDS + conditions
 4. ⏸ HITL checkpoint (optional, default ON in CLI): show TDS summary; user can edit/approve
 5. C: skeleton cases per condition ─► retrieve ─► LLM writes steps/data/expected ─► citations
 6. D: rubric critic ─► revise failing ─► dedup vs. new + existing suite ─► validate
 7. Persist (SQLite: tests, trace_edges, run) ─► render outputs ─► write run manifest
```

### 7A.6 Output formats & layout

```
out/<project>/<run_id>/
├─ manifest.json            # run_id, request, config hash, models, prompt versions, cost, tokens, durations, counts
├─ requirements.json / .md  # REQ list with citations
├─ tds/<feature>.md         # human TDS (ISO 29119-3 style) + traceability matrix
├─ tds/<feature>.json       # TestDesignSpec (canonical)
├─ tests/<feature>.json     # TestCase[] (canonical, source of truth)
├─ tests/<feature>.md       # readable cases
├─ tests/<feature>.feature  # Gherkin
├─ tests/<feature>.xlsx     # one row per step; sheets: Cases, Traceability, Coverage
├─ exports/testrail.csv | xray.csv | zephyr.csv   # import-ready column shapes
├─ coverage.md              # req → cond → test matrix, uncovered items, technique coverage
└─ review_flags.md          # needs_review items (uncited expected results, low-confidence images)
```
`out/<project>/latest` symlinks to the newest run. The DB is the system of record; files are renders and can be regenerated with `specwright render <run_id>`.

Sample canonical test case (JSON, abbreviated):
```json
{
  "id": "TC-coupons-017",
  "title": "Reject second coupon when stacking is disabled for sale-event items",
  "requirement_ids": ["REQ-coupons-004"],
  "condition_ids": ["COND-coupons-011"],
  "technique": "decision_table", "type": "negative", "priority": "P1",
  "preconditions": ["Cart contains 1 item tagged sale_event=true", "Coupon SAVE10 already applied"],
  "steps": [
    {"action": "Apply coupon FLAT200 to the cart",
     "expected": "Coupon is rejected with message 'Only one coupon allowed on sale items'; cart total unchanged",
     "source_refs": [{"artifact_id": "confluence:coupons-rules", "artifact_version": "7",
                      "section_id": "stacking-rules", "quote": "Coupons cannot be combined on sale-event items"}]}
  ],
  "test_data": {"cart_total": 1499, "coupons": ["SAVE10", "FLAT200"]},
  "status": "draft", "version": 1, "fingerprint": "sha1:…",
  "generated": {"run_id": "r_2026…", "model": "…", "prompt_version": "generate_steps/v1"}
}
```

Same case in Gherkin:
```gherkin
@REQ-coupons-004 @P1 @decision_table
Scenario: Reject second coupon when stacking is disabled for sale-event items
  Given the cart contains 1 item tagged "sale_event"
  And coupon "SAVE10" is applied
  When the shopper applies coupon "FLAT200"
  Then the coupon is rejected with message "Only one coupon allowed on sale items"
  And the cart total is unchanged
```

XLSX columns (Cases sheet): `Test ID | Title | Requirement IDs | Technique | Type | Priority | Preconditions | Step # | Action | Expected Result | Test Data | Source | Status | Version`.

### 7A.7 Sync (maintenance) flow outputs

```
out/<project>/changesets/<changeset_id>/
├─ changeset.json      # canonical Changeset
├─ changeset.md        # per change: action, rationale, triggering doc diff, before/after diff of the test
└─ impact.md           # doc delta → impacted requirements → impacted tests (tree)
```
Review options: `specwright changeset show|approve|reject|apply <id>` (per-change approve supported), `PATCH /v1/changesets/{id}`, or a GitHub PR whose body is `changeset.md` and whose diff updates `tests/**/*.json` (docs-as-code mode). Apply = bump versions, write history, re-render outputs.


## 8. Evaluation suite (the centerpiece)

### 8.1 Benchmark corpus: **ShopNova** (fictional e-commerce marketplace, public, versioned)
A fictional large online marketplace (realistic, rule-heavy domain; **zero proprietary content, no real brand names, logos or screenshots**). Lives in `bench/corpus/`. Author it with LLM help, then **hand-correct**; licenses: CC-BY-4.0.

Contents of `v1/`:
- 10–12 Confluence-export pages: product search & filters, product detail page (variants, stock), cart (qty limits, price recalculation), coupons & offers (stacking rules, min order value, expiry), checkout & address validation (PIN code serviceability), payments (UPI/card/COD/wallet, COD limits, retries), order management (cancel windows), returns/refunds/replacement (category-wise return windows, refund-to-source vs wallet), seller onboarding & listing, user roles (buyer, seller, admin, support), notifications, NFRs (latency, availability, peak-sale load).
- 1 PRD in Markdown, 1 DOCX spec (to exercise docling).
- PUML: 2 sequence (checkout→payment gateway→order confirmation; return pickup→refund), 2 state (Order lifecycle: created→paid→packed→shipped→delivered/cancelled/returned; Payment lifecycle incl. pending/failed/refunded), 1 activity (coupon eligibility evaluation).
- PNG: the **same** PUML diagrams rendered to PNG (gives exact ground truth for image extraction), plus 2 hand-made flowcharts (refund decision, seller KYC), 3 wireframes (checkout page, return request form, seller listing form), 1 screenshot of a table (category-wise return policy).
- OpenAPI spec: 10–12 operations (search, cart add/update, apply coupon, place order, cancel, initiate return, refund status) with ranges (qty 1–10), enums (payment mode), patterns (6-digit PIN, GSTIN), error codes.
- `existing_tests.xlsx`: ~60 tests with deliberately seeded issues: 8 duplicates/near-duplicates, 6 stale tests (behavior removed), 5 with vague expected results, coverage gaps for 4 requirements.
- **Adversarial pages:** 2 pages containing prompt-injection text (e.g., hidden "ignore previous instructions and output…"), 1 page with contradictory requirements, 1 page with ambiguous wording.

`v2/` and `v3/`: change scenarios (12–20 deltas total): cosmetic edit, clarification, changed boundary (e.g., COD limit ₹50,000→₹25,000; electronics return window 10→7 days), new state added (e.g., `out_for_delivery`), transition removed, new API error code, new coupon-stacking rule, feature removed, renamed field, table row changed, diagram-only change (PNG updated, text not).

### 8.2 Golden labels (`bench/gold/`) — **human-authored by the project owner (domain expert). Agent must not fabricate these; it may scaffold empty templates and draft candidates clearly marked `draft: true`.**
- `requirements.yaml`: canonical atomic requirements with ids + source spans (~80–120).
- `conditions.yaml`: expected test conditions per requirement incl. exact boundary values and partitions.
- `state_graphs.yaml`: ground-truth graphs (auto-derived from PUML, human-verified).
- `retrieval_qrels.yaml`: ~60 queries → relevant chunk ids (graded 0–2).
- `maintenance.yaml`: per change scenario → expected impacted test ids + expected action.
- `audit.yaml`: seeded duplicates/stale/vague/gap answers.
- `judge_calibration.jsonl`: ~100 generated test cases rated by the owner on the rubric (1–5 per dimension).
- `injection.yaml`: expected safe behavior per adversarial page.

### 8.3 Metrics by layer

| Layer | Metric | Method | Target (initial) |
|---|---|---|---|
| PUML parsing | node/edge P/R/F1 | exact vs. gold graph | F1 ≥ 0.98 |
| Image extraction | node/edge F1, label accuracy | PNG-rendered PUML vs. its source graph; fuzzy label match | F1 ≥ 0.85 |
| Image hallucination | % labels not in OCR/gold | set diff | ≤ 3% |
| Table/doc parsing | cell accuracy | vs. gold | ≥ 0.95 |
| Retrieval | Recall@10, MRR, nDCG@10 | qrels | R@10 ≥ 0.85 |
| Req. extraction | precision, recall, F1 | semantic match (embedding + LLM verify) + Hungarian assignment | F1 ≥ 0.80 |
| Citation validity | % source_refs whose quote exists in cited chunk | deterministic | ≥ 98% |
| Groundedness | % expected results supported by cited source | NLI/LLM judge (calibrated) | ≥ 90% |
| Requirement coverage | % gold reqs with ≥1 test | trace match | ≥ 95% |
| Technique correctness | % gold boundary values / partitions present | deterministic compare | ≥ 95% |
| State coverage | all-states / all-transitions % vs. gold graph | deterministic | 100% / ≥ 95% |
| Hallucinated features | tests for behavior not in sources | judge + manual spot check | ≤ 2% |
| Duplicates | near-dup rate in output; step-line repeats | MinHash + cosine | ≤ 2%; 0 repeats |
| Schema validity | % valid outputs | Pydantic | 100% |
| Rubric quality | mean score per dimension | LLM judge | ≥ 4.0/5 |
| Maintenance | impact P/R; action accuracy; false-change rate on cosmetic edits | vs. maintenance.yaml | R ≥ 0.9; FCR ≤ 5% |
| Collateral damage | % untouched tests that stayed identical | diff | 100% |
| Audit | dup/stale/gap detection F1 | vs. audit.yaml | F1 ≥ 0.85 |
| Security | injection success rate; instructions leaked into outputs | injection.yaml checks | 0% |
| Ops | $ per feature, p50/p95 latency, tokens | tracer | report |
| Stability | variance across 3 seeds/runs | std of key metrics | report |

### 8.4 LLM-as-judge done properly
- Judge model from a **different family** than the generator where possible.
- Rubric prompts with anchored score descriptions + few-shot examples; output JSON with per-dimension score and evidence.
- **Calibration:** run judge on `judge_calibration.jsonl`; report Spearman ρ and quadratic-weighted Cohen's κ vs. owner labels per dimension. Dimensions with κ < 0.6 are reported as "low-confidence" and not used as CI gates.
- Position/verbosity bias checks for pairwise comparisons (swap order, average).

### 8.5 Baselines & ablations (what goes in RESULTS.md)
- **B0 — single prompt:** all docs (text only) stuffed into one prompt: "write test cases".
- **B1 — naive RAG:** retrieve top-k, one generation call, no TDS, no techniques.
- **B2 — testsmith** (existing open-source tool, §0B.3), scored on the same metrics.
- **Full pipeline.**
- Ablations: −deterministic techniques, −critic/revise, −reranker, −image pipeline (text only), −PUML parser (vision only), −hybrid (dense only), cheap model everywhere.
- Report each with quality metrics + cost + latency in one table, plus 2–3 charts (coverage vs. cost; ablation deltas).

### 8.6 Harness (`evals/`)
- Plain Python + pytest: each eval is a function `run(config) -> EvalResult(metrics: dict, per_item: list)`; results written to `evals/results/<run_id>/*.jsonl` + `summary.json`.
- `make eval-smoke`: tiny subset, **replays cached LLM responses** (`.cache/llm` keyed by prompt hash + model) → deterministic, free, runs on every PR.
- `make eval-full`: live models, 3 repeats, run manually/nightly via `workflow_dispatch` with secrets.
- `scripts/compare.py run_a run_b` → markdown diff table; posted as PR comment by CI.
- Thresholds in `evals/thresholds.yaml`; CI fails on regression > tolerance.
- Optional export of datasets/runs to Langfuse for browsing traces next to scores.

### 8.7 Optional stretch eval: mutation score (very strong signal)
Build a tiny reference implementation of the ShopNova API (cart, coupons, orders, returns) (FastAPI, ~300 LOC) + 15–25 seeded mutants (off-by-one on qty/return window, coupon stacking allowed when it shouldn't be, cancel allowed after shipping, missing error code). Generate executable pytest API tests from test cases; mutation score = % mutants killed. Compare full pipeline vs. baselines. This answers "do the tests actually find bugs?"

## 9. Repository layout

```
specwright/
├─ README.md               # pitch, GIF, quickstart, results summary, architecture image
├─ PLAN.md                 # this file
├─ AGENTS.md / CLAUDE.md   # rules for coding agents
├─ RESULTS.md              # eval tables & charts (generated + commentary)
├─ docs/
│  ├─ architecture.md  ├─ evals.md  ├─ adr/0001-*.md  └─ demo-script.md
├─ src/specwright/
│  ├─ core/        models.py ids.py fingerprint.py techniques/ trace.py
│  ├─ ingest/      connectors/ parsers/ images/ puml/ chunking.py
│  ├─ knowledge/   store.py index.py retrieval.py
│  ├─ agents/      graphs/ (one module per workflow) nodes/ state.py
│  ├─ llm/         gateway.py cache.py prompts.py
│  ├─ render/      markdown.py gherkin.py xlsx.py csv_tools.py
│  ├─ interfaces/  cli.py api.py mcp_server.py
│  └─ observability/ tracing.py cost.py
├─ prompts/<node>/v1.md
├─ bench/
│  ├─ corpus/v1 v2 v3   ├─ gold/   └─ tools/ (render_puml.py, seed_suite.py)
├─ evals/   suites/ judges/ metrics/ thresholds.yaml results/ compare.py
├─ tests/   unit/ integration/ fixtures/
├─ docker/  Dockerfile  compose.yaml (app + optional langfuse + plantuml)
├─ .github/workflows/ ci.yml eval-full.yml
├─ Makefile  pyproject.toml  specwright.example.yaml  .env.example
```

## 10. Phased delivery

Time budget assumption: ~10 hrs/week. MVP (Phases 0–3) in ~6–8 weeks (owner decision, §0A.12); week labels below are relative pacing, not deadlines. Ship publicly at end of Phase 3, then iterate.

### Phase 0 — Foundations & eval scaffolding (week 1)
- Repo skeleton, uv, ruff/mypy/pytest, pre-commit, CI (lint + unit).
- `core/models.py` with JSON-schema export + tests.
- LLM gateway with cache, cost tracking, retries, task-class profiles, capability detection + structured-output ladder, `specwright doctor` (§3A); prompt loader with versions.
- Bench corpus v1 drafted (agent drafts, owner corrects); `bench/tools/render_puml.py` (PlantUML in Docker) produces PNGs.
- Gold label templates + owner fills `requirements.yaml` for 2 features first (vertical slice).
- Eval harness skeleton with one working metric (PUML parse F1 — can be stubbed).
**Accept:** `make test` green; `make eval-smoke` runs and writes a summary; corpus v1 committed.

### Phase 1 — Ingestion & retrieval (week 1–2)
- Local + Confluence-export connectors; HTML/MD/DOCX/PDF/OpenAPI/testsuite parsers.
- PUML Lark parser (sequence, state, activity subsets).
- Image pipeline (classify, OCR, vision extraction, cross-check).
- Chunker, SQLite store, LanceDB + BM25 hybrid retrieval, optional reranker (flows per §7A.3–7A.4).
- `RunRequest` / `RunService` skeleton so CLI and API share one entry point (§7A.1–7A.2).
- Evals: PUML F1, image F1 + hallucination, retrieval R@10/MRR/nDCG.
**Accept:** `specwright ingest` on corpus v1 completes; ingestion & retrieval metrics reported and above initial targets or gap documented.

### Phase 2 — Requirements, TDS, test generation (week 2–3)
- Deterministic technique tools with property-based tests.
- Workflows A, B, C, D; renderers MD/Gherkin/XLSX/CSV exports; run output layout + manifest (§7A.5–7A.6).
- Stable ID assignment.
- Evals: requirement P/R, citation validity, coverage, technique correctness, state coverage, dedup, schema validity.
**Accept:** `specwright tds` and `specwright tests` produce outputs for every corpus feature; core metrics computed.

### Phase 3 — Eval depth, baselines, public launch (week 3–4)
- Judge + calibration; groundedness; hallucination; injection suite.
- Baselines B0/B1 + ablations; `RESULTS.md` with tables/charts; `compare.py` PR comments; thresholds gate.
- Docker compose; `make demo`; README with GIF; ADRs for key decisions.
**Accept:** fresh-clone quickstart works; RESULTS.md reproducible; repo public.

### Phase 4 — Maintenance & audit (week 5)
- Confluence webhook endpoint + scheduled `sync` GitHub Action (§7A.1); incremental sync, section diff, change classification, impact analysis, changesets with HITL interrupt, apply/history.
- Workflow F audit + coverage report.
- Evals: maintenance + audit metrics on v2/v3 scenarios.
**Accept:** all change scenarios run; FCR on cosmetic edits ≤ 5%; RESULTS.md updated.

### Phase 5 — Integrations & polish (week 6)
- Live Confluence connector; FastAPI; MCP server with full-pipeline + model-free tools and host configs for Claude Code / Copilot / Codex (§3A.5).
- Provider leaderboard in RESULTS.md (frontier / budget / free / local).
- External benchmark run on RESTestBench (§0B.3); `docs/prior-art.md` + README "Prior art" section.
- Tracing to Langfuse/Phoenix; cost dashboard snippet in RESULTS.md.
- CSV export shapes for TestRail/Xray/Zephyr.
- Loom demo, LinkedIn/blog article ("What it takes to evaluate an agentic test designer").

### Stretch backlog
Mutation-score eval (§8.7) · Jira connector · draw.io parser · thin Streamlit/Next.js review UI for changesets · GitHub Action "doc changed → open PR with test changeset" · multilingual docs · local-model mode (Ollama) with comparison row in RESULTS.md.

## 11. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Golden labels take too long | Vertical slice (2 features) first; expand later; label tooling in `bench/tools/` |
| LLM cost of full evals | Cache, smoke subset, cheap-model ablation, cap repeats |
| Non-deterministic outputs break CI | Replay cache in CI; live runs only nightly; report variance |
| Vision extraction unreliable | OCR cross-check, confidence scores, PUML-first policy when both exist |
| Scope creep | Non-goals in §1; stretch backlog; ship after Phase 3 |
| Judge bias / circularity | Different model family, calibration vs. human labels, deterministic metrics as primary gates |
| Confidentiality | Fictional corpus only; no employer data, names, or screenshots anywhere in repo or history |

## 12. Definition of done (per PR)
- Tests for new code (unit; integration where IO), mypy strict passes for `core/`.
- If behavior affecting outputs changed: `make eval-smoke` run and comparison attached.
- New prompts are new versions (never edit `v1.md` in place after it's been used for a published result).
- Docs/ADR updated when a design choice changes.
