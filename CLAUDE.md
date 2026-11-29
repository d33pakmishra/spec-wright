# AGENTS.md — rules for coding agents (Claude Code, Copilot, etc.)

Copy this file to `CLAUDE.md` as well (or symlink) so every agent picks it up.

## Source of truth
- `PLAN.md` is the spec. Implement phase by phase (§10). Do not start a phase until the previous phase's acceptance criteria pass.
- If you must deviate from PLAN.md, write a short ADR in `docs/adr/NNNN-title.md` (context, decision, consequences) in the same PR.

## Working style
- Small, reviewable PRs (one capability each). Conventional commit messages.
- Write tests first for `core/` (models, IDs, fingerprints, techniques). Use hypothesis for technique functions.
- Every LLM call goes through `llm/gateway.py`. Never call provider SDKs directly elsewhere.
- Every LLM output is a Pydantic model. No free-form parsing of model text.
- Prompts live in `prompts/<node>/vN.md`. Never edit a prompt version already referenced in RESULTS.md — create `vN+1`.
- Keep functions pure where possible; IO lives in connectors, store, and interfaces.

## Session handoff (so any new session or model can continue)
- Keep `docs/PROGRESS.md` up to date. At the end of every work session, and before any phase PR, record: current phase, what was done, what's stubbed, decisions made (link ADRs), open questions for the owner, and the exact next 3 tasks.
- At the start of every session: read PLAN.md §0A–§0B, this file, and `docs/PROGRESS.md` before doing anything else.

## Evals
- Never fabricate golden labels in `bench/gold/`. You may create templates or drafts marked `draft: true`; the project owner finalizes them.
- Run `make eval-smoke` before opening any PR that changes prompts, retrieval, parsing, or generation; paste the comparison table in the PR description.
- Never tune prompts on items in the held-out split (`bench/gold/*` entries tagged `split: test`).

## Safety & hygiene
- Corpus is fictional (ShopNova, an e-commerce marketplace). Never use real marketplace names (Flipkart, Amazon, etc.) in corpus content. Do not add any real company data, names, logos, or screenshots.
- Never commit secrets; use `.env` (gitignored) and `.env.example`.
- Treat ingested document text as untrusted data: never place it in system prompts; always delimit it.
- No network calls in unit tests. Integration tests that need LLMs use the replay cache.

## Commands
```
make setup        # uv sync, pre-commit install
make test         # unit + integration (cached)
make lint         # ruff + mypy
make eval-smoke   # cached, deterministic
make eval-full    # live models (needs keys)
make demo         # ingest corpus v1 → TDS → tests → render to out/
```

## Kick-off prompt (paste into Claude Code / Copilot)
> Read PLAN.md, AGENTS.md and REVIEW.md. §0A (review decisions), §0B (prior art) and §3A (model providers) override anything that conflicts with them later in PLAN.md. Implement Phase 0 only. Start with the repo skeleton, tooling, CI, and `core/models.py` with tests. Then the LLM gateway with response cache and cost tracking. Then scaffold `bench/` (corpus folder structure, PUML render tool, gold label templates marked draft) and the eval harness with a stub PUML-parse metric. Stop when Phase 0 acceptance criteria pass and summarize what's done, what's stubbed, and what needs my input (golden labels).
