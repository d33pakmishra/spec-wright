"""SYNTHETIC retrieval suite over the real draft corpus chunks.

Queries are generated from the chunks themselves (a seeded sample of each chunk's most distinctive
terms, minus words in its heading), so the relevant chunk is known by construction. It checks that
ingest + index + RRF work and compares BM25 / dense / hybrid. It is NOT a quality claim about real
user queries (no owner-written qrels exist yet; PLAN §0A deferred them): reported as synthetic."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from evals.metrics.retrieval import ndcg_at_k, recall_at_k, reciprocal_rank
from evals.stats import bootstrap_ci, wilson_interval
from evals.types import EvalResult, MetricValue
from specwright.ingest.connectors.local import LocalFolderConnector
from specwright.ingest.parsers.registry import Unsupported, parse_document
from specwright.knowledge.retrieval import BM25, HybridIndex, embedding_text, tokenize
from specwright.knowledge.store import Store

CORPUS = Path(__file__).resolve().parents[2] / "bench" / "corpus" / "v1" / "files"
N_TERMS = 5
SEED = 7


def build_store() -> Store:
    store = Store()
    for raw in LocalFolderConnector(CORPUS, ["**/*.md", "**/*.puml", "**/*.yaml"]).fetch():
        try:
            store.upsert(parse_document(raw), "synthetic-retrieval")
        except Unsupported:
            continue
    return store


def make_queries(index: HybridIndex, seed: int = SEED) -> list[tuple[str, str]]:
    """``[(query, relevant_chunk_id)]``: distinctive terms of each chunk, sampled with a seed."""
    rng = random.Random(seed)  # noqa: S311 - not security
    chunks = [index.chunk(cid) for cid in sorted(index._chunks)]
    bm = BM25({c.id: embedding_text(c) for c in chunks})
    out: list[tuple[str, str]] = []
    for c in chunks:
        heading = set(tokenize(" ".join(c.section_path)))
        terms = sorted(
            {t for t in tokenize(c.text) if t not in heading and len(t) > 3},
            key=lambda t: (-bm.idf.get(t, 0.0), t),
        )[:14]
        if len(terms) < N_TERMS:
            continue
        out.append((" ".join(sorted(rng.sample(terms, N_TERMS))), c.id))
    return out


def run(config: dict[str, Any] | None = None) -> EvalResult:
    index = HybridIndex(build_store())
    index.build()
    queries = make_queries(index)
    metrics: dict[str, MetricValue] = {}
    per_item: list[dict[str, Any]] = []
    for mode in ("bm25", "dense", "hybrid"):
        hits10, rr, nd = 0, [], []
        for q, rel_id in queries:
            ranked = [h.chunk_id for h in index.search(q, 10, mode=mode)]
            rel = {rel_id: 2}
            hit = recall_at_k(ranked, rel, 10)
            hits10 += int(hit)
            rr.append(reciprocal_rank(ranked, rel))
            nd.append(ndcg_at_k(ranked, rel, 10))
            if mode == "hybrid" and not hit:
                per_item.append({"query": q, "relevant": rel_id, "top": ranked[:3]})
        n = len(queries)
        lo, hi = wilson_interval(hits10, n)
        mlo, mhi = bootstrap_ci(rr, seed=0)
        metrics[f"{mode}_recall_at_10"] = MetricValue(
            value=hits10 / n, k=hits10, n=n, ci_low=lo, ci_high=hi, note="synthetic"
        )
        metrics[f"{mode}_mrr"] = MetricValue(
            value=sum(rr) / n, n=n, ci_low=mlo, ci_high=mhi, note="synthetic"
        )
        metrics[f"{mode}_ndcg_at_10"] = MetricValue(value=sum(nd) / n, n=n, note="synthetic")
    return EvalResult(
        suite="retrieval_synthetic",
        metrics=metrics,
        per_item=per_item,
        meta={
            "synthetic": True,
            "n_queries": len(queries),
            "seed": SEED,
            "embedder": index.embedder.name,
            "note": "self-retrieval with term sampling; dense side is the hashing embedder (ADR 0004)",
        },
    )
