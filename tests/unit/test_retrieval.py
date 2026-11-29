from __future__ import annotations

import numpy as np
import pytest

from specwright.ingest.parsers.markdown import parse_markdown
from specwright.ingest.types import RawDocument
from specwright.knowledge.retrieval import BM25, HashingEmbedder, HybridIndex, rrf, tokenize
from specwright.knowledge.store import Store


def store_with(pages: dict[str, str]) -> Store:
    s = Store()
    for uri, text in pages.items():
        s.upsert(
            parse_markdown(RawDocument(uri=uri, data=text.encode(), mime="m", version="v")), "r"
        )
    return s


PAGES = {
    "cart.md": "---\nfeature: cart\n---\n# Cart\n\n## Quantity\n\nA line item holds between 1 and 10 units.\n",
    "returns.md": "---\nfeature: returns\n---\n# Returns\n\n## Window\n\nElectronics can be returned within 10 days of delivery.\n",
    "coupons.md": "---\nfeature: coupons\n---\n# Coupons\n\n## Stacking\n\nOnly one coupon applies unless the coupon is stackable.\n",
}


def test_tokenize_drops_stopwords_and_keeps_identifiers() -> None:
    assert tokenize("The CART_QTY_OUT_OF_RANGE code is in v1.2") == [
        "cart_qty_out_of_range",
        "code",
        "v1.2",
    ]


def test_bm25_ranks_the_matching_doc_first_and_is_deterministic() -> None:
    bm = BM25(
        {
            "a": "return window electronics days",
            "b": "coupon stacking rules",
            "c": "cart quantity limit",
        }
    )
    r1 = bm.rank("electronics return window")
    assert r1[0][0] == "a"
    assert r1 == bm.rank("electronics return window")
    assert bm.rank("zzz unseen") == []
    assert [d for d, _ in bm.rank("x", allowed={"b"})] == []


def test_rrf_is_rank_based_and_rewards_agreement() -> None:
    fused = rrf([["a", "b", "c"], ["b", "a", "d"]])
    assert fused["a"] == pytest.approx(1 / 61 + 1 / 62)
    assert fused["b"] == fused["a"]
    assert fused["a"] > fused["c"]
    # scaling a ranking's "scores" can never matter: only ranks are used
    assert rrf([["x", "y"]]) == {"x": 1 / 61, "y": 1 / 62}


def test_hashing_embedder_is_deterministic_normalised_and_similarity_aware() -> None:
    e = HashingEmbedder()
    v = e.embed(["return window electronics", "return window electronics", "coupon stacking"])
    assert np.array_equal(v[0], v[1])
    assert float(np.linalg.norm(v[0])) == pytest.approx(1.0, abs=1e-5)
    near = e.embed(["electronics return window days"])[0]
    assert float(v[0] @ near) > float(v[2] @ near)
    assert e.embed([""])[0].sum() == 0  # empty text -> zero vector, no NaN


def test_hybrid_search_finds_the_right_section_in_each_mode() -> None:
    idx = HybridIndex(store_with(PAGES))
    assert idx.build() == 3
    for mode in ("hybrid", "bm25", "dense"):
        hits = idx.search("how many days to return electronics", 3, mode=mode)
        assert idx.chunk(hits[0].chunk_id).source_ref.artifact_id == "file:returns.md"
    assert idx.build() == 0  # embeddings are cached in the store


def test_filters_by_feature_kind_and_modality() -> None:
    idx = HybridIndex(store_with(PAGES))
    idx.build()
    only = idx.search("coupon quantity return", 10, feature="cart")
    assert {idx.chunk(h.chunk_id).source_ref.artifact_id for h in only} == {"file:cart.md"}
    assert idx.search("coupon", 5, kinds={"openapi"}) == []
    assert idx.search("coupon", 5, modalities={"table"}) == []


def test_search_before_build_is_an_error_and_ties_are_stable() -> None:
    idx = HybridIndex(store_with(PAGES))
    with pytest.raises(RuntimeError, match="build"):
        idx.search("x")
    idx.build()
    a = [h.chunk_id for h in idx.search("units coupon days", 10)]
    assert a == [h.chunk_id for h in idx.search("units coupon days", 10)]


def test_reindex_after_update_drops_stale_vectors() -> None:
    s = store_with(PAGES)
    idx = HybridIndex(s)
    idx.build()
    s.upsert(
        parse_markdown(
            RawDocument(
                uri="cart.md",
                data=b"# Cart\n\nnow completely different words about wallets.\n",
                mime="m",
                version="v2",
            )
        ),
        "r2",
    )
    assert idx.build() == 1
    top = idx.search("wallets", 1)[0]
    assert "wallets" in idx.chunk(top.chunk_id).text
