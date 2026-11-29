# 0003: Corpus v1 is drafted by Claude Opus although the generator is a Claude model

## Context
PLAN §0A.1 requires the benchmark corpus to be drafted with a different model family than the one used
for generation, so the corpus does not favour the generator's own phrasing. The frontier profile's
generator is Anthropic (`claude-sonnet-5-5`). The owner chose (Phase 0 review, B1) to have Claude Opus
draft corpus v1 now and to keep Claude as generator, accepting a deviation from §0A.1.

## Decision
- Claude Opus drafts the 3 dev features (cart, coupons, returns) and 3 test features (payments,
  order-management, checkout) of corpus v1. Every file is marked `draft: true` and
  `drafted_by: claude-opus`. The owner corrects each file; only then is `draft` flipped.
- The deviation is disclosed wherever results are reported: `RESULTS.md` must state that corpus and
  generator share a model family, and a non-Claude generator row (the `free`/`budget` profiles use
  Gemini/DeepSeek) is reported next to the Claude rows so the effect can be seen.
- Test-split gold is still written by the owner by hand, never from agent drafts (§0A.1 unchanged).
- Corpus drafts contain no gold labels and no seeded answers.

## Consequences
- Scores for Claude generators on this corpus may be optimistic (shared phrasing/structure). Treat
  cross-family rows as the more trustworthy comparison until a non-Claude-drafted corpus exists.
- If the owner later swaps the drafter or generator family, only this ADR and the disclosure need to change.
