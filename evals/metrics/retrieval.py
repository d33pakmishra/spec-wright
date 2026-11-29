"""Ranked-retrieval metrics. ``relevance`` maps doc id -> grade (0-2)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


def recall_at_k(ranked: Sequence[str], relevance: Mapping[str, int], k: int) -> float:
    rel = {d for d, g in relevance.items() if g > 0}
    if not rel:
        raise ValueError("no relevant documents")
    return len(rel & set(ranked[:k])) / len(rel)


def reciprocal_rank(ranked: Sequence[str], relevance: Mapping[str, int]) -> float:
    for i, d in enumerate(ranked, start=1):
        if relevance.get(d, 0) > 0:
            return 1.0 / i
    return 0.0


def ndcg_at_k(ranked: Sequence[str], relevance: Mapping[str, int], k: int) -> float:
    def dcg(grades: Sequence[int]) -> float:
        return float(sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(grades)))

    ideal = sorted((g for g in relevance.values() if g > 0), reverse=True)[:k]
    if not ideal:
        raise ValueError("no relevant documents")
    return dcg([relevance.get(d, 0) for d in ranked[:k]]) / dcg(ideal)
