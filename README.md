# Specwright (placeholder name)

> **Status: Phase 1 (ingestion and retrieval).** Documents are ingested and searchable; nothing generates tests yet. See [`docs/PROGRESS.md`](docs/PROGRESS.md).

Specwright reads software documentation (Markdown / Confluence-style pages, PlantUML diagrams, OpenAPI specs, existing tests) and produces a **Test Design Specification**, **traceable test cases**, and **maintenance changesets** when the docs change. LLMs handle understanding; deterministic code handles combinatorics (boundary values, partitions, state-transition coverage). Every claim cites its source, and every design decision is meant to be backed by a measured eval, not an assertion.

[`PLAN.md`](PLAN.md) is the spec, [`AGENTS.md`](AGENTS.md) the rules for coding agents, [`REVIEW.md`](REVIEW.md) the pre-code design review.

## Quickstart (Phase 0)

```bash
make setup        # uv sync + git hooks
make test         # unit + integration (sockets are blocked by tests/conftest.py)
make lint         # ruff + mypy
make eval-smoke   # deterministic smoke eval, writes evals/results/<run>/summary.json
uv run specwright doctor          # show provider/model/capability table (add --probe for live pings)
make plantuml-jar && make bench-render   # render bench PUML to PNG (needs Java)
make synth                         # deterministic multi-format synthetic corpus -> bench/synthetic/
uv run specwright init && uv run specwright ingest   # ingest the configured sources (incremental)
uv run specwright search "cash on delivery limit"    # hybrid BM25 + dense (RRF) search
```

## Prior art

Generating test cases from requirements with an LLM is not new. This list is from the project plan (surveyed Nov 2026) and **must be re-verified before launch**.

- Commercial/Marketplace tools (BrowserStack Test Management AI, Atlassian Rovo agents, several Jira/Xray/Zephyr apps): generate cases from tickets or pages inside a test-management tool.
- Open source: [testsmith](https://github.com/priyankshah217/testsmith) is the closest. It will be run as baseline B2 and compared fairly (see PLAN §0B).
- Research: GHL (technique selection then generation), RESTestBench (mutation-scored REST tests), a 2026 survey of NL-requirements to test generation.

What Specwright aims to add, each only if backed by a number in `RESULTS.md`: a public benchmark with a frozen held-out split, deterministic test-design math with separately measured parameter extraction, maintenance as reviewable diffs, and a canary-based prompt-injection eval.

## License

Not yet chosen (owner decision, see `docs/PROGRESS.md`). The benchmark corpus is intended to be CC-BY-4.0.
