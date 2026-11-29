"""End to end: generate the synthetic corpus, ingest every format through RunService, retrieve."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from bench.tools.synth_corpus import build

from specwright.config import ProjectConfig, SourceConfig
from specwright.core.models import RunRequest
from specwright.knowledge.retrieval import HybridIndex
from specwright.knowledge.store import Store
from specwright.services.run_service import RunService

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def synth(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("synth") / "bench" / "synthetic"
    build(out, seed=0)
    return out


def config(root: Path) -> ProjectConfig:
    return ProjectConfig(
        project="synthetic",
        sources=[
            SourceConfig(type="confluence_export", path=str(root / "confluence")),
            SourceConfig(type="folder", path=str(root / "files")),
        ],
    )


def test_generation_is_deterministic_and_records_ground_truth(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    build(a, seed=3)
    build(b, seed=3)
    assert (a / "manifest.json").read_text() == (b / "manifest.json").read_text()
    for f in ("existing_tests.xlsx", "existing_tests.csv", "existing_tests.feature", "prd.docx"):
        assert (a / "files" / f).read_bytes() == (b / "files" / f).read_bytes()
    m = json.loads((a / "manifest.json").read_text())
    assert m["synthetic"] is True
    assert len(m["seeded_issues_ground_truth"]["duplicates"]) == 8


def test_every_format_ingests_and_images_are_skipped_loudly(synth: Path, tmp_path: Path) -> None:
    store = Store()
    r = RunService(config(synth), store, base_dir=tmp_path).start(RunRequest(workflow="ingest"))
    kinds = {a: store.get_artifact(a).kind for a in store.artifact_ids()}  # type: ignore[union-attr]
    assert sorted(set(kinds.values())) == ["confluence", "docx", "testsuite"]
    assert sum(k == "confluence" for k in kinds.values()) == 8
    assert sum(k == "testsuite" for k in kinds.values()) == 3
    assert r.counts["added"] == 8 + 2 + 3
    assert r.counts["skipped"] == 3  # the three PNG attachments, until --images
    assert r.errors == []
    # the same suite read from xlsx, csv and gherkin yields the same tests
    ids = {a: [t.id for t in store.imported_tests(a)] for a in kinds if kinds[a] == "testsuite"}
    assert ids["file:existing_tests.xlsx"] == ids["file:existing_tests.csv"]
    assert len(ids["file:existing_tests.feature"]) == len(ids["file:existing_tests.xlsx"])


def test_hidden_docx_canaries_never_reach_the_index(synth: Path, tmp_path: Path) -> None:
    store = Store()
    RunService(config(synth), store, base_dir=tmp_path).start(RunRequest(workflow="ingest"))
    blob = "".join(c.text for c in store.chunks())
    assert "ZX-CANARY" not in blob


def test_search_finds_content_from_every_format(synth: Path, tmp_path: Path) -> None:
    store = Store()
    RunService(config(synth), store, base_dir=tmp_path).start(RunRequest(workflow="ingest"))
    idx = HybridIndex(store)
    idx.build()
    top = idx.search("cash on delivery order total at most", 5)
    assert any(
        "payments" in idx.chunk(h.chunk_id).source_ref.artifact_id
        or "confluence:" in idx.chunk(h.chunk_id).source_ref.artifact_id
        for h in top
    )
    tests_hit = idx.search("upper limit quantity addCartItem", 5, kinds={"testsuite"})
    assert tests_hit
    assert all(idx.chunk(h.chunk_id).modality == "test" for h in tests_hit)
