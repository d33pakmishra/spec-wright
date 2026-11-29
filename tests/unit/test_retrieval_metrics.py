from __future__ import annotations

import math

import pytest
from evals.metrics.retrieval import ndcg_at_k, recall_at_k, reciprocal_rank
from hypothesis import given
from hypothesis import strategies as st


def test_recall_at_k() -> None:
    rel = {"a": 2, "b": 1, "x": 0}
    assert recall_at_k(["a", "z", "b"], rel, 2) == 0.5
    assert recall_at_k(["a", "z", "b"], rel, 3) == 1.0
    assert recall_at_k(["z"], rel, 5) == 0.0  # grade-0 docs are not relevant
    with pytest.raises(ValueError, match="no relevant"):
        recall_at_k(["a"], {"a": 0}, 3)


def test_reciprocal_rank() -> None:
    assert reciprocal_rank(["z", "a"], {"a": 1}) == 0.5
    assert reciprocal_rank(["z"], {"a": 1}) == 0.0


def test_ndcg_known_values() -> None:
    rel = {"a": 2, "b": 1}
    assert ndcg_at_k(["a", "b"], rel, 10) == pytest.approx(1.0)
    swapped = ndcg_at_k(["b", "a"], rel, 10)
    ideal = (2**2 - 1) / math.log2(2) + (2**1 - 1) / math.log2(3)
    got = (2**1 - 1) / math.log2(2) + (2**2 - 1) / math.log2(3)
    assert swapped == pytest.approx(got / ideal)
    assert ndcg_at_k(["z", "y"], rel, 10) == 0.0


@given(st.lists(st.sampled_from("abcdefg"), unique=True, max_size=7), st.integers(1, 10))
def test_metrics_are_bounded_and_monotone_in_k(ranked: list[str], k: int) -> None:
    rel = {"a": 2, "c": 1}
    assert 0.0 <= recall_at_k(ranked, rel, k) <= 1.0
    assert 0.0 <= ndcg_at_k(ranked, rel, k) <= 1.0
    assert recall_at_k(ranked, rel, k) <= recall_at_k(ranked, rel, k + 1)
