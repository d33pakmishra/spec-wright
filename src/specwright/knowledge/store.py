"""SQLite system of record (PLAN §7A.3). Stdlib ``sqlite3``: zero extra dependencies (ADR 0004).

* Upsert by chunk id; chunks of superseded versions are deleted, version history is kept
  (``artifact_history``) so maintenance can diff text between versions.
* Incremental: an artifact whose ``(id, content_hash)`` is unchanged is skipped.
* Structured objects (DiagramGraph, API operations) live here and are fetched by id; they feed the
  deterministic tools and are never embedded.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import numpy as np

from specwright.core.models import Artifact, Chunk, DiagramGraph
from specwright.ingest.types import ApiOperation, ImportedTest, ParsedDocument

SCHEMA_VERSION = 1
UpsertResult = Literal["added", "updated", "unchanged"]

_DDL = """
CREATE TABLE IF NOT EXISTS artifact(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, uri TEXT NOT NULL,
  version TEXT NOT NULL, content_hash TEXT NOT NULL, fetched_at TEXT NOT NULL,
  metadata TEXT NOT NULL, text TEXT NOT NULL, removed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS artifact_history(
  artifact_id TEXT NOT NULL, version TEXT NOT NULL, content_hash TEXT NOT NULL, text TEXT NOT NULL,
  recorded_at TEXT NOT NULL, PRIMARY KEY(artifact_id, content_hash));
CREATE TABLE IF NOT EXISTS section(
  artifact_id TEXT NOT NULL, id TEXT NOT NULL, path TEXT NOT NULL, level INTEGER NOT NULL,
  start INTEGER NOT NULL, "end" INTEGER NOT NULL, text TEXT NOT NULL, PRIMARY KEY(artifact_id, id));
CREATE TABLE IF NOT EXISTS chunk(
  id TEXT PRIMARY KEY, artifact_id TEXT NOT NULL, section_id TEXT, modality TEXT NOT NULL,
  content_hash TEXT NOT NULL, body TEXT NOT NULL, ord INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS chunk_artifact ON chunk(artifact_id, ord);
CREATE TABLE IF NOT EXISTS diagram_graph(
  artifact_id TEXT NOT NULL, idx INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(artifact_id, idx));
CREATE TABLE IF NOT EXISTS api_op(
  artifact_id TEXT NOT NULL, operation_id TEXT NOT NULL, body TEXT NOT NULL,
  PRIMARY KEY(artifact_id, operation_id));
CREATE TABLE IF NOT EXISTS imported_test(
  artifact_id TEXT NOT NULL, test_id TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(artifact_id, test_id));
CREATE TABLE IF NOT EXISTS trace_edge(
  src_type TEXT NOT NULL, src_id TEXT NOT NULL, dst_type TEXT NOT NULL, dst_id TEXT NOT NULL,
  kind TEXT NOT NULL, PRIMARY KEY(src_type, src_id, dst_type, dst_id, kind));
CREATE TABLE IF NOT EXISTS ingest_log(
  rowid INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, artifact_id TEXT NOT NULL,
  action TEXT NOT NULL, content_hash TEXT, warnings TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS embedding(
  chunk_id TEXT PRIMARY KEY, model TEXT NOT NULL, dim INTEGER NOT NULL, vec BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS index_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class StoreError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path: Path | str = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        if self.path != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
        ver = self.db.execute("PRAGMA user_version").fetchone()[0]
        if ver not in (0, SCHEMA_VERSION):
            raise StoreError(f"store schema v{ver} is newer than this code (v{SCHEMA_VERSION})")
        self.db.executescript(_DDL)
        self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.db
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    # ------------------------------------------------------------------ artifacts
    def artifact_hash(self, artifact_id: str) -> str | None:
        row = self.db.execute(
            "SELECT content_hash FROM artifact WHERE id=? AND removed=0", (artifact_id,)
        ).fetchone()
        return None if row is None else str(row[0])

    def artifact_ids(self, *, kind: str | None = None) -> list[str]:
        q = "SELECT id FROM artifact WHERE removed=0"
        args: list[object] = []
        if kind:
            q, args = q + " AND kind=?", [kind]
        return [r[0] for r in self.db.execute(q + " ORDER BY id", args)]

    def get_artifact(self, artifact_id: str) -> Artifact | None:
        r = self.db.execute("SELECT * FROM artifact WHERE id=?", (artifact_id,)).fetchone()
        if r is None:
            return None
        return Artifact(
            id=r["id"],
            kind=r["kind"],
            title=r["title"],
            uri=r["uri"],
            version=r["version"],
            content_hash=r["content_hash"],
            fetched_at=datetime.fromisoformat(r["fetched_at"]),
            metadata=json.loads(r["metadata"]),
        )

    def artifact_text(self, artifact_id: str) -> str | None:
        r = self.db.execute("SELECT text FROM artifact WHERE id=?", (artifact_id,)).fetchone()
        return None if r is None else str(r[0])

    def history(self, artifact_id: str) -> list[tuple[str, str]]:
        """``[(content_hash, text)]`` of every version ever ingested, oldest first."""
        rows = self.db.execute(
            "SELECT content_hash, text FROM artifact_history WHERE artifact_id=? ORDER BY recorded_at, rowid",
            (artifact_id,),
        )
        return [(r[0], r[1]) for r in rows]

    def upsert(self, doc: ParsedDocument, run_id: str, *, force: bool = False) -> UpsertResult:
        art = doc.artifact
        prev = self.artifact_hash(art.id)
        if prev == art.content_hash and not force:
            self._log(run_id, art.id, "unchanged", art.content_hash, doc.warnings)
            return "unchanged"
        result: UpsertResult = "added" if prev is None else "updated"
        with self.tx() as db:
            # superseded chunks/embeddings/records are removed; text history is kept
            db.execute(
                "DELETE FROM embedding WHERE chunk_id IN (SELECT id FROM chunk WHERE artifact_id=?)",
                (art.id,),
            )
            for table in ("chunk", "section", "diagram_graph", "api_op", "imported_test"):
                db.execute(f"DELETE FROM {table} WHERE artifact_id=?", (art.id,))  # noqa: S608 - fixed names
            db.execute(
                "INSERT OR REPLACE INTO artifact(id,kind,title,uri,version,content_hash,fetched_at,metadata,text,removed)"
                " VALUES(?,?,?,?,?,?,?,?,?,0)",
                (
                    art.id,
                    art.kind,
                    art.title,
                    art.uri,
                    art.version,
                    art.content_hash,
                    art.fetched_at.isoformat(),
                    json.dumps(art.metadata, sort_keys=True, default=str),
                    doc.text,
                ),
            )
            db.execute(
                "INSERT OR IGNORE INTO artifact_history VALUES(?,?,?,?,?)",
                (art.id, art.version, art.content_hash, doc.text, _now()),
            )
            db.executemany(
                'INSERT INTO section(artifact_id,id,path,level,start,"end",text) VALUES(?,?,?,?,?,?,?)',
                [
                    (art.id, s.id, json.dumps(s.path), s.level, s.start, s.end, s.text)
                    for s in doc.sections
                ],
            )
            db.executemany(
                "INSERT INTO chunk(id,artifact_id,section_id,modality,content_hash,body,ord) VALUES(?,?,?,?,?,?,?)",
                [
                    (
                        c.id,
                        art.id,
                        c.source_ref.section_id,
                        c.modality,
                        c.content_hash,
                        c.model_dump_json(),
                        i,
                    )
                    for i, c in enumerate(doc.chunks)
                ],
            )
            db.executemany(
                "INSERT INTO diagram_graph VALUES(?,?,?)",
                [(art.id, i, g.model_dump_json()) for i, g in enumerate(doc.diagrams)],
            )
            db.executemany(
                "INSERT OR REPLACE INTO imported_test VALUES(?,?,?)",
                [(art.id, t.id, t.model_dump_json()) for t in doc.tests],
            )
            db.executemany(
                "INSERT INTO api_op VALUES(?,?,?)",
                [(art.id, o.operation_id, o.model_dump_json()) for o in doc.api_ops],
            )
        self._log(run_id, art.id, result, art.content_hash, doc.warnings)
        return result

    def mark_removed(self, present: set[str], run_id: str) -> list[str]:
        """Artifacts no longer produced by any source are soft-removed (history is kept)."""
        gone = [a for a in self.artifact_ids() if a not in present]
        for aid in gone:
            with self.tx() as db:
                db.execute("UPDATE artifact SET removed=1 WHERE id=?", (aid,))
                db.execute(
                    "DELETE FROM embedding WHERE chunk_id IN (SELECT id FROM chunk WHERE artifact_id=?)",
                    (aid,),
                )
                db.execute("DELETE FROM chunk WHERE artifact_id=?", (aid,))
            self._log(run_id, aid, "removed", None, [])
        return gone

    def log_event(self, run_id: str, artifact_id: str, action: str, message: str = "") -> None:
        """Record non-ingest outcomes such as ``error`` (partial failure: others continue)."""
        self._log(run_id, artifact_id, action, None, [message] if message else [])

    def _log(
        self,
        run_id: str,
        artifact_id: str,
        action: str,
        content_hash: str | None,
        warnings: Sequence[str],
    ) -> None:
        run = run_id
        with self.tx() as db:
            db.execute(
                "INSERT INTO ingest_log(run_id,artifact_id,action,content_hash,warnings,ts) VALUES(?,?,?,?,?,?)",
                (run, artifact_id, action, content_hash, json.dumps(list(warnings)), _now()),
            )

    def ingest_log(self, run_id: str | None = None) -> list[dict[str, object]]:
        q = "SELECT run_id, artifact_id, action, warnings FROM ingest_log"
        args: list[object] = []
        if run_id:
            q, args = q + " WHERE run_id=?", [run_id]
        return [
            {"run_id": r[0], "artifact_id": r[1], "action": r[2], "warnings": json.loads(r[3])}
            for r in self.db.execute(q + " ORDER BY rowid", args)
        ]

    # ------------------------------------------------------------------ chunks and records
    def chunks(self, artifact_id: str | None = None, modality: str | None = None) -> list[Chunk]:
        q = "SELECT body FROM chunk WHERE 1=1"
        args: list[object] = []
        if artifact_id:
            q, args = q + " AND artifact_id=?", [*args, artifact_id]
        if modality:
            q, args = q + " AND modality=?", [*args, modality]
        return [
            Chunk.model_validate_json(r[0])
            for r in self.db.execute(q + " ORDER BY artifact_id, ord", args)
        ]

    def get_chunk(self, chunk_id: str) -> Chunk | None:
        r = self.db.execute("SELECT body FROM chunk WHERE id=?", (chunk_id,)).fetchone()
        return None if r is None else Chunk.model_validate_json(r[0])

    def diagrams(self, artifact_id: str) -> list[DiagramGraph]:
        rows = self.db.execute(
            "SELECT body FROM diagram_graph WHERE artifact_id=? ORDER BY idx", (artifact_id,)
        )
        return [DiagramGraph.model_validate_json(r[0]) for r in rows]

    def api_ops(self, artifact_id: str) -> list[ApiOperation]:
        rows = self.db.execute(
            "SELECT body FROM api_op WHERE artifact_id=? ORDER BY operation_id", (artifact_id,)
        )
        return [ApiOperation.model_validate_json(r[0]) for r in rows]

    def imported_tests(self, artifact_id: str | None = None) -> list[ImportedTest]:
        q = "SELECT body FROM imported_test"
        args: list[object] = []
        if artifact_id:
            q, args = q + " WHERE artifact_id=?", [artifact_id]
        return [
            ImportedTest.model_validate_json(r[0])
            for r in self.db.execute(q + " ORDER BY artifact_id, rowid", args)
        ]

    # ------------------------------------------------------------------ traceability
    def add_trace_edge(
        self, src_type: str, src_id: str, dst_type: str, dst_id: str, kind: str
    ) -> None:
        with self.tx() as db:
            db.execute(
                "INSERT OR IGNORE INTO trace_edge VALUES(?,?,?,?,?)",
                (src_type, src_id, dst_type, dst_id, kind),
            )

    def trace_edges(
        self, *, src_id: str | None = None, dst_id: str | None = None, kind: str | None = None
    ) -> list[tuple[str, str, str, str, str]]:
        q = "SELECT * FROM trace_edge WHERE 1=1"
        args: list[object] = []
        for col, val in (("src_id", src_id), ("dst_id", dst_id), ("kind", kind)):
            if val is not None:
                q, args = f"{q} AND {col}=?", [*args, val]
        return [tuple(r) for r in self.db.execute(q + " ORDER BY 1,2,3,4,5", args)]

    # ------------------------------------------------------------------ embeddings / index meta
    def set_meta(self, key: str, value: str) -> None:
        with self.tx() as db:
            db.execute("INSERT OR REPLACE INTO index_meta VALUES(?,?)", (key, value))

    def meta(self, key: str) -> str | None:
        r = self.db.execute("SELECT value FROM index_meta WHERE key=?", (key,)).fetchone()
        return None if r is None else str(r[0])

    def put_embeddings(self, model: str, chunk_ids: Sequence[str], vectors: np.ndarray) -> None:
        """Changing the embedding model forces a re-index: refuse to mix vectors (PLAN §7A.3)."""
        current = self.meta("embedding_model")
        if current is not None and current != model:
            raise StoreError(f"index was built with {current!r}; re-index to switch to {model!r}")
        vectors = np.asarray(vectors, dtype=np.float32)
        with self.tx() as db:
            db.execute("INSERT OR REPLACE INTO index_meta VALUES('embedding_model', ?)", (model,))
            db.executemany(
                "INSERT OR REPLACE INTO embedding VALUES(?,?,?,?)",
                [
                    (cid, model, int(vectors.shape[1]), vectors[i].tobytes())
                    for i, cid in enumerate(chunk_ids)
                ],
            )

    def embeddings(self) -> tuple[list[str], np.ndarray]:
        rows = self.db.execute(
            "SELECT chunk_id, dim, vec FROM embedding ORDER BY chunk_id"
        ).fetchall()
        if not rows:
            return [], np.zeros((0, 0), dtype=np.float32)
        return [r[0] for r in rows], np.vstack(
            [np.frombuffer(r[2], dtype=np.float32) for r in rows]
        )

    def chunks_missing_embeddings(self) -> list[Chunk]:
        rows = self.db.execute(
            "SELECT body FROM chunk WHERE id NOT IN (SELECT chunk_id FROM embedding) ORDER BY artifact_id, ord"
        )
        return [Chunk.model_validate_json(r[0]) for r in rows]
