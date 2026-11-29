from __future__ import annotations

import json
from pathlib import Path

import pytest

from specwright.config import FeatureConfig, ProjectConfig, SourceConfig, load_project_config
from specwright.core.models import RunRequest, Scope
from specwright.knowledge.store import Store
from specwright.services.run_service import NotImplementedWorkflowError, RunService, feature_tags

ROOT = Path(__file__).resolve().parents[2]


def project(tmp: Path, **features: list[str]) -> tuple[ProjectConfig, Path]:
    docs = tmp / "docs"
    docs.mkdir(exist_ok=True)
    cfg = ProjectConfig(
        project="p",
        sources=[SourceConfig(type="folder", path="docs", include=["**/*"])],
        features={k: FeatureConfig(globs=v) for k, v in features.items()},
        output={"dir": "out/"},
    )
    return cfg, docs


def req(**scope: list[str]) -> RunRequest:
    return RunRequest(workflow="ingest", scope=Scope(**scope))


def test_ingest_then_incremental_then_change_and_removal(tmp_path: Path) -> None:
    cfg, docs = project(tmp_path, cart=["cart*"])
    (docs / "cart.md").write_text("# Cart\n\nmax 10.\n")
    (docs / "other.md").write_text("# Other\n\nx.\n")
    store = Store()
    svc = RunService(cfg, store, base_dir=tmp_path)
    assert svc.start(req()).counts == {"added": 2}
    assert svc.start(req()).counts == {"unchanged": 2}
    (docs / "cart.md").write_text("# Cart\n\nmax 25.\n")
    (docs / "other.md").unlink()
    r = svc.start(req())
    assert r.counts == {"updated": 1, "removed": 1}
    assert store.artifact_ids() == ["file:cart.md"]


def test_feature_tags_from_globs_and_stored_on_the_artifact(tmp_path: Path) -> None:
    cfg, docs = project(tmp_path, cart=["cart*"], coupons=["coupon*"])
    (docs / "cart.md").write_text("# Cart\n")
    store = Store()
    RunService(cfg, store, base_dir=tmp_path).start(req())
    art = store.get_artifact("file:cart.md")
    assert art is not None
    assert art.metadata["features"] == ["cart"]
    assert feature_tags("coupon_rules.md", cfg) == ["coupons"]


def test_changing_the_features_map_reindexes_unchanged_documents(tmp_path: Path) -> None:
    cfg, docs = project(tmp_path, cart=["cart*"])
    (docs / "cart.md").write_text("# Cart\n")
    store = Store()
    RunService(cfg, store, base_dir=tmp_path).start(req())
    cfg2, _ = project(tmp_path, cart=["cart*"], extra=["cart*"])
    r = RunService(cfg2, store, base_dir=tmp_path).start(req())
    assert r.counts.get("updated") == 1  # tags changed, so the artifact is refreshed
    art = store.get_artifact("file:cart.md")
    assert art is not None
    assert art.metadata["features"] == ["cart", "extra"]


def test_one_bad_document_does_not_stop_the_others(tmp_path: Path) -> None:
    cfg, docs = project(tmp_path)
    (docs / "good.md").write_text("# Good\n\nok.\n")
    (docs / "bad.puml").write_text("@startuml\n!include /etc/passwd\n@enduml\n")
    (docs / "photo.bin").write_bytes(b"\x00\x01")
    store = Store()
    r = RunService(cfg, store, base_dir=tmp_path).start(req())
    assert r.counts == {"added": 1, "error": 1, "skipped": 1}
    assert not r.ok
    assert any("PumlSecurityError" in e for e in r.errors)
    assert store.artifact_ids() == ["file:good.md"]
    # a failed run must not soft-delete documents it simply could not parse
    assert "removed" not in r.counts


def test_scoped_run_only_touches_named_artifacts_and_never_removes(tmp_path: Path) -> None:
    cfg, docs = project(tmp_path)
    (docs / "a.md").write_text("# A\n")
    (docs / "b.md").write_text("# B\n")
    store = Store()
    svc = RunService(cfg, store, base_dir=tmp_path)
    svc.start(req())
    (docs / "a.md").write_text("# A changed\n")
    (docs / "b.md").write_text("# B changed\n")
    r = svc.start(req(artifact_ids=["file:a.md"]))
    assert r.counts == {"updated": 1}
    assert "B changed" not in (store.artifact_text("file:b.md") or "")


def test_manifest_is_written_with_latest_symlink(tmp_path: Path) -> None:
    cfg, docs = project(tmp_path)
    (docs / "a.md").write_text("# A\n")
    r = RunService(cfg, Store(), base_dir=tmp_path).start(req())
    assert r.manifest_path is not None
    m = json.loads(r.manifest_path.read_text())
    assert m["run_id"] == r.run_id
    assert m["counts"] == {"added": 1}
    assert m["usd"] == 0.0
    assert m["config_hash"].startswith("sha256:")
    latest = r.manifest_path.parent.parent / "latest"
    assert latest.is_symlink()
    assert (latest / "manifest.json").exists()


def test_other_workflows_fail_loudly_not_silently(tmp_path: Path) -> None:
    cfg, _ = project(tmp_path)
    with pytest.raises(NotImplementedWorkflowError, match="Phase 2"):
        RunService(cfg, Store(), base_dir=tmp_path).start(RunRequest(workflow="generate"))


def test_unsupported_source_type_is_an_error(tmp_path: Path) -> None:
    cfg = ProjectConfig(project="p", sources=[SourceConfig(type="confluence", path="x")])
    r = RunService(cfg, Store(), base_dir=tmp_path).start(req())
    assert any("not supported yet" in e for e in r.errors)


def test_example_config_loads_and_covers_the_frozen_split() -> None:
    cfg = load_project_config(ROOT / "specwright.example.yaml")
    from evals.splits import load_split

    split = load_split()
    assert set(cfg.features) == set(split["dev"]) | set(split["test"])
