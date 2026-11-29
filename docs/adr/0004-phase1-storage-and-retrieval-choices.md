# 0004: Phase 1 storage and retrieval deviate from PLAN §3.1 (stdlib SQLite, own BM25, pluggable embedder)

## Context
PLAN §3.1 names SQLModel, LanceDB, `bm25s` and `bge-small` via fastembed. Phase 1 needs ingestion,
a store and retrieval that run in CI and in `make demo` with **zero keys and no model downloads**
(PLAN §0A.9), on a corpus of a few hundred chunks. Retrieval is only used for dedup, impact fallback,
audit and small-context local models (PLAN §0A.6), not for workflows A-C.

## Decision
- **Store:** stdlib `sqlite3` with a small hand-written schema (`knowledge/store.py`) instead of SQLModel:
  no ORM dependency, explicit transactions, `PRAGMA user_version` for migrations.
- **Lexical:** an in-repo Okapi BM25 (about 40 lines, deterministic tie-break by id) instead of `bm25s`.
- **Dense:** an `Embedder` protocol. Default `HashingEmbedder` (signed hashed uni/bi-grams, deterministic,
  no dependencies); `FastEmbedder` (bge-small) is available via the `retrieval` extra. Vectors are stored in
  SQLite as float32 blobs and searched by brute-force cosine (fine at this scale). The embedding model name
  is recorded and a change forces a re-index.
- **Vector DB:** LanceDB is deferred until the corpus is large enough for it to matter; the `HybridIndex`
  interface hides the storage.
- **Fusion:** RRF only (no score weights), as PLAN §0A.6 requires.

## Consequences
- The default "dense" signal is lexical-ish. Retrieval metrics on it are reported as such and the real
  embedder must be benchmarked before any claim about dense retrieval quality.
- Swapping in LanceDB/fastembed later touches `retrieval.py` and `store.py` only.
- Fewer dependencies and faster CI, at the cost of owning ~150 lines of retrieval code (covered by tests).
