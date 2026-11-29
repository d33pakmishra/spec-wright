"""Hybrid retrieval: BM25 + dense, merged with Reciprocal Rank Fusion (PLAN §0A.6).

RRF is rank-based, so there are **no score weights**. Retrieval is for dedup, impact fallback,
audit and small-context local models; workflows A-C use trace-scoped context instead.

The dense side is pluggable. The default :class:`HashingEmbedder` is deterministic and
dependency-free (hashed word uni/bi-grams): good enough for plumbing, evals and CI. A real model
(`fastembed`, extra ``retrieval``) is a drop-in :class:`Embedder`."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from typing import Protocol

import numpy as np

from specwright.core.models import Chunk
from specwright.knowledge.store import Store

_TOKEN = re.compile(r"[a-z0-9_]+(?:[.\-][a-z0-9_]+)*", re.IGNORECASE)
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "will",
        "with",
    ]
)
RRF_K = 60


def tokenize(text: str) -> list[str]:
    return [t for t in (m.group(0).lower() for m in _TOKEN.finditer(text)) if t not in _STOP]


def embedding_text(chunk: Chunk) -> str:
    """Section path as a prefix ("PRD > Returns > Refund rules: ...") per PLAN §5.4."""
    return " > ".join(chunk.section_path) + ": " + chunk.text if chunk.section_path else chunk.text


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> np.ndarray: ...


class HashingEmbedder:
    """Signed feature hashing of word unigrams and bigrams, L2-normalised. Deterministic."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim
        self.name = f"hashing-{dim}-v1"

    def _h(self, token: str) -> tuple[int, float]:
        d = hashlib.blake2b(token.encode(), digest_size=8).digest()
        n = int.from_bytes(d, "little")
        return n % self.dim, 1.0 if (n >> 63) & 1 else -1.0

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            toks = tokenize(text)
            for tok in [*toks, *(f"{a}_{b}" for a, b in pairwise(toks))]:
                j, sign = self._h(tok)
                out[i, j] += sign
            norm = float(np.linalg.norm(out[i]))
            if norm:
                out[i] /= norm
        return out


class FastEmbedder:  # pragma: no cover - needs the `retrieval` extra and a model download
    def __init__(self, model: str = "BAAI/bge-small-en-v1.5") -> None:
        from fastembed import TextEmbedding

        self.name = f"fastembed/{model}"
        self._m = TextEmbedding(model_name=model)

    def embed(self, texts: list[str]) -> np.ndarray:
        v = np.vstack(list(self._m.embed(texts))).astype(np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


class BM25:
    """Okapi BM25 with deterministic tie-breaking (by doc id)."""

    def __init__(self, docs: dict[str, str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tf = {i: Counter(tokenize(t)) for i, t in docs.items()}
        self.len = {i: sum(c.values()) for i, c in self.tf.items()}
        self.avg = (sum(self.len.values()) / len(self.len)) if self.len else 0.0
        df: Counter[str] = Counter()
        for c in self.tf.values():
            df.update(c.keys())
        n = len(self.tf)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def rank(self, query: str, allowed: set[str] | None = None) -> list[tuple[str, float]]:
        q = tokenize(query)
        scores: dict[str, float] = {}
        for doc, tf in self.tf.items():
            if allowed is not None and doc not in allowed:
                continue
            s = 0.0
            for t in q:
                f = tf.get(t, 0)
                if f:
                    norm = f + self.k1 * (1 - self.b + self.b * self.len[doc] / (self.avg or 1.0))
                    s += self.idf.get(t, 0.0) * f * (self.k1 + 1) / norm
            if s > 0:
                scores[doc] = s
        return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def rrf(rankings: list[list[str]], k: int = RRF_K) -> dict[str, float]:
    """Reciprocal Rank Fusion: score(d) = sum 1/(k + rank). Rank-based: no score weights."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking, start=1):
            fused[doc] = fused.get(doc, 0.0) + 1.0 / (k + rank)
    return fused


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    score: float
    bm25_rank: int | None
    dense_rank: int | None


class HybridIndex:
    def __init__(self, store: Store, embedder: Embedder | None = None) -> None:
        self.store = store
        self.embedder = embedder or HashingEmbedder()
        self._chunks: dict[str, Chunk] = {}
        self._bm25: BM25 | None = None
        self._ids: list[str] = []
        self._mat = np.zeros((0, 0), dtype=np.float32)

    def build(self) -> int:
        """Embed any chunk without a vector, then load BM25 + vectors. Returns #newly embedded."""
        missing = self.store.chunks_missing_embeddings()
        if missing:
            vecs = self.embedder.embed([embedding_text(c) for c in missing])
            self.store.put_embeddings(self.embedder.name, [c.id for c in missing], vecs)
        self._chunks = {c.id: c for c in self.store.chunks()}
        self._bm25 = BM25({cid: embedding_text(c) for cid, c in self._chunks.items()})
        self._ids, self._mat = self.store.embeddings()
        return len(missing)

    def _allowed(
        self, kinds: set[str] | None, modalities: set[str] | None, feature: str | None
    ) -> set[str] | None:
        if not (kinds or modalities or feature):
            return None
        arts = {
            a: self.store.get_artifact(a) for a in {c.artifact_id for c in self._chunks.values()}
        }
        ok: set[str] = set()
        for cid, c in self._chunks.items():
            art = arts[c.artifact_id]
            if art is None:
                continue
            feats = art.metadata.get("features") or [
                art.metadata.get("front_matter", {}).get("feature")
            ]
            if kinds and art.kind not in kinds:
                continue
            if modalities and c.modality not in modalities:
                continue
            if feature and feature not in feats:
                continue
            ok.add(cid)
        return ok

    def search(
        self,
        query: str,
        k: int = 12,
        *,
        kinds: set[str] | None = None,
        modalities: set[str] | None = None,
        feature: str | None = None,
        pool: int = 30,
        mode: str = "hybrid",
    ) -> list[Hit]:
        if self._bm25 is None:
            raise RuntimeError("call build() first")
        allowed = self._allowed(kinds, modalities, feature)
        lexical = [cid for cid, _ in self._bm25.rank(query, allowed)][:pool]
        dense: list[str] = []
        if len(self._ids):
            q = self.embedder.embed([query])[0]
            sims = self._mat @ q
            order = sorted(range(len(self._ids)), key=lambda i: (-float(sims[i]), self._ids[i]))
            dense = [
                self._ids[i]
                for i in order
                if (allowed is None or self._ids[i] in allowed) and sims[i] > 0
            ][:pool]
        rankings = {"hybrid": [lexical, dense], "bm25": [lexical], "dense": [dense]}[mode]
        fused = rrf(rankings)
        lrank = {c: i for i, c in enumerate(lexical, 1)}
        drank = {c: i for i, c in enumerate(dense, 1)}
        ranked = sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
        return [Hit(cid, score, lrank.get(cid), drank.get(cid)) for cid, score in ranked]

    def chunk(self, chunk_id: str) -> Chunk:
        return self._chunks[chunk_id]
