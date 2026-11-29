# ShopNova benchmark corpus

A **fictional** e-commerce marketplace used as a public, versioned benchmark (PLAN §8.1).

Rules (AGENTS.md, PLAN §0A.1):
- **No real brand names, logos, screenshots or company data.** Never name or imitate a real marketplace or brand.
- Licence of corpus content: CC-BY-4.0 (owner to confirm; see `docs/PROGRESS.md`).
- LLM-assisted drafting is allowed, then hand-corrected by the owner. Drafts must come from a *different
  model family* than the one used for generation, and must be marked `draft` until corrected.
- Frozen split by feature (`bench/gold/split.yaml`): dev = cart, coupons, returns; test = payments,
  order-management, checkout, plus all v3 deltas.

```
v1/  baseline docs        v2/  deltas (>= 15 total with v3; at least 10 cosmetic / no-op)
v3/  held-out deltas
  confluence/   Confluence-style export (HTML/XML), offline
  files/md      PRD and feature pages in Markdown
  files/puml    PlantUML sources (sequence, state, activity subsets)
  files/png     PNGs rendered from the PUML (idealised: say so when reporting image metrics)
  files/openapi OpenAPI specs
  files/docx    DOCX spec (exercises the docs extra, Phase 1)
```

Status: v1 **drafted** (6 feature pages, PRD, glossary, OpenAPI, 3 PUML), all marked `draft` pending owner review, see `v1/README.md`. v2/v3 not started.

PNG rendering: `make plantuml-jar && make bench-render`. Sources are scanned for `!include*` and rendered with
`PLANTUML_SECURITY_PROFILE=SANDBOX`.
