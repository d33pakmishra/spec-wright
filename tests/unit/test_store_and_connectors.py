from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from specwright.ingest.connectors.local import LocalFolderConnector, is_ignored
from specwright.ingest.parsers.markdown import parse_markdown
from specwright.ingest.parsers.registry import Unsupported, parse_document
from specwright.ingest.types import ParsedDocument, RawDocument
from specwright.knowledge.store import Store, StoreError


def md_doc(text: str, uri: str = "a.md", version: str = "v1") -> ParsedDocument:
    return parse_markdown(
        RawDocument(uri=uri, data=text.encode(), mime="text/markdown", version=version)
    )


# ------------------------------------------------------------------ store
def test_upsert_added_updated_unchanged_and_history_kept() -> None:
    s = Store()
    assert s.upsert(md_doc("# A\n\nlimit is 10.\n"), "r1") == "added"
    assert s.upsert(md_doc("# A\n\nlimit is 10.\n"), "r2") == "unchanged"
    assert s.upsert(md_doc("# A\n\nlimit is 25.\n"), "r3") == "updated"
    hist = s.history("file:a.md")
    assert len(hist) == 2
    assert "limit is 10" in hist[0][1]
    assert "limit is 25" in hist[1][1]
    assert [e["action"] for e in s.ingest_log()] == ["added", "unchanged", "updated"]


def test_update_removes_chunks_of_the_superseded_version() -> None:
    s = Store()
    s.upsert(md_doc("# A\n\n## One\n\nfirst.\n\n## Two\n\nsecond.\n"), "r1")
    before = {c.id for c in s.chunks("file:a.md")}
    s.upsert(md_doc("# A\n\n## One\n\nfirst changed.\n"), "r2")
    after = {c.id for c in s.chunks("file:a.md")}
    dropped = before - after
    assert any("/two#" in c for c in dropped)  # the removed section's chunk is gone
    assert not any("/two#" in c for c in after)
    assert s.artifact_text("file:a.md") is not None
    assert "second" not in s.artifact_text("file:a.md")  # type: ignore[operator]


def test_chunk_round_trip_preserves_source_refs() -> None:
    s = Store()
    doc = md_doc("# A\n\nsome text here.\n")
    s.upsert(doc, "r1")
    c = s.chunks()[0]
    assert c == doc.chunks[0]
    assert s.get_chunk(c.id) == c
    assert s.get_chunk("nope") is None


def test_diagrams_and_api_ops_are_stored_by_artifact(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2] / "bench/corpus/v1/files"
    s = Store()
    for rel in ("puml/order_lifecycle.puml", "openapi/shopnova.openapi.yaml"):
        p = root / rel
        s.upsert(
            parse_document(RawDocument(uri=rel, data=p.read_bytes(), mime="x", version="v")), "r1"
        )
    assert len(s.diagrams("file:puml/order_lifecycle.puml")[0].edges) == 13
    assert len(s.api_ops("file:openapi/shopnova.openapi.yaml")) == 14


def test_removed_artifacts_are_soft_deleted_with_history() -> None:
    s = Store()
    s.upsert(md_doc("# A\n\nx.\n", "a.md"), "r1")
    s.upsert(md_doc("# B\n\ny.\n", "b.md"), "r1")
    assert s.mark_removed({"file:a.md"}, "r2") == ["file:b.md"]
    assert s.artifact_ids() == ["file:a.md"]
    assert s.chunks("file:b.md") == []
    assert s.history("file:b.md")  # history survives
    # re-adding resurrects it
    assert s.upsert(md_doc("# B\n\ny.\n", "b.md"), "r3") in {"added", "updated"}
    assert "file:b.md" in s.artifact_ids()


def test_failed_upsert_rolls_back_completely(monkeypatch: pytest.MonkeyPatch) -> None:
    s = Store()
    s.upsert(md_doc("# A\n\nold.\n"), "r1")
    doc = md_doc("# A\n\nnew content.\n")
    doc.chunks[0] = doc.chunks[0].model_copy()
    original = s.db.executemany

    def boom(sql: str, rows: object) -> object:
        if "INSERT INTO chunk" in sql:
            raise RuntimeError("disk full")
        return original(sql, rows)  # type: ignore[arg-type]

    class Wrapper:
        def __init__(self, db: object) -> None:
            self._db = db

        def __getattr__(self, name: str) -> object:
            return getattr(self._db, name)

        def executemany(self, sql: str, rows: object) -> object:
            return boom(sql, rows)

    real = s.db
    s.db = Wrapper(real)  # type: ignore[assignment]
    with pytest.raises(RuntimeError, match="disk full"):
        s.upsert(doc, "r2")
    s.db = real
    assert "old." in (s.artifact_text("file:a.md") or "")  # nothing half-written


def test_trace_edges_are_idempotent_and_queryable() -> None:
    s = Store()
    s.add_trace_edge("chunk", "c1", "requirement", "REQ-cart-001", "derived_from")
    s.add_trace_edge("chunk", "c1", "requirement", "REQ-cart-001", "derived_from")
    assert len(s.trace_edges(src_id="c1")) == 1
    assert s.trace_edges(dst_id="REQ-cart-001", kind="derived_from")
    assert s.trace_edges(kind="covered_by") == []


def test_embedding_model_change_requires_reindex() -> None:
    s = Store()
    s.upsert(md_doc("# A\n\ntext.\n"), "r1")
    ids = [c.id for c in s.chunks()]
    s.put_embeddings("m1", ids, np.ones((len(ids), 4), dtype=np.float32))
    with pytest.raises(StoreError, match="re-index"):
        s.put_embeddings("m2", ids, np.ones((len(ids), 4), dtype=np.float32))
    got_ids, mat = s.embeddings()
    assert got_ids == sorted(ids)
    assert mat.shape == (len(ids), 4)
    assert s.chunks_missing_embeddings() == []


def test_store_persists_to_disk_and_rejects_a_newer_schema(tmp_path: Path) -> None:
    path = tmp_path / "s.sqlite3"
    s = Store(path)
    s.upsert(md_doc("# A\n\nx.\n"), "r1")
    s.close()
    assert Store(path).artifact_ids() == ["file:a.md"]
    import sqlite3

    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version=99")
    db.commit()
    db.close()
    with pytest.raises(StoreError, match="newer"):
        Store(path)


# ------------------------------------------------------------------ connector
def test_connector_globs_ignore_file_and_default_excludes(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/a.md").write_text("# a")
    (tmp_path / "docs/drafts").mkdir()
    (tmp_path / "docs/drafts/b.md").write_text("# b")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git/c.md").write_text("# c")
    (tmp_path / "skip.md").write_text("# skip")
    (tmp_path / ".specwrightignore").write_text("# comment\ndrafts/\nskip.md\n")
    got = sorted(d.uri for d in LocalFolderConnector(tmp_path, ["**/*.md"]).fetch())
    assert got == ["docs/a.md"]


def test_connector_records_versions_and_never_follows_symlinks_out(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.md").write_text("# a")
    secret = tmp_path / "secret.md"
    secret.write_text("# top secret")
    os.symlink(secret, root / "link.md")
    conn = LocalFolderConnector(root, ["*.md"])
    docs = list(conn.fetch())
    assert [d.uri for d in docs] == ["a.md"]
    assert docs[0].version.startswith("sha256:")
    assert any("symlink escapes root" in s for s in conn.skipped)


def test_ignore_pattern_semantics() -> None:
    assert is_ignored("a/drafts/x.md", ["drafts/"])
    assert is_ignored("x.tmp", ["*.tmp"])
    assert not is_ignored("a/keep.md", ["drafts/", "*.tmp"])


# ------------------------------------------------------------------ registry
def raw(uri: str, data: bytes) -> RawDocument:
    return RawDocument(uri=uri, data=data, mime="x", version="v")


def test_registry_dispatch_and_loud_skips() -> None:
    assert parse_document(raw("a.md", b"# t\n")).artifact.kind == "markdown"
    assert parse_document(raw("a.puml", b"@startuml\n[*] --> A\n@enduml")).artifact.kind == "puml"
    assert (
        parse_document(
            raw("api.yaml", b"openapi: 3.0.3\ninfo: {title: t, version: '1'}\npaths: {}\n")
        ).artifact.kind
        == "openapi"
    )
    with pytest.raises(Unsupported, match="not an OpenAPI"):
        parse_document(raw("other.yaml", b"a: 1\n"))
    with pytest.raises(Unsupported, match="no parser"):
        parse_document(raw("x.bin", b"\x00"))
