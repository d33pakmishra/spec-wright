"""The renderer is tested with a fake subprocess: no Java, Docker or network needed."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from bench.tools import render_puml as rp

from specwright.ingest.puml.security import PumlSecurityError


def fake_run_factory(png: bytes = rp.PNG_MAGIC + b"data", returncode: int = 0) -> Any:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        out = Path(cmd[cmd.index("-o") + 1])
        stem = Path(cmd[-1]).stem
        if returncode == 0:
            (out / f"{stem}.png").write_bytes(png)
        return subprocess.CompletedProcess(cmd, returncode, "", "boom")

    fake_run.calls = calls  # type: ignore[attr-defined]
    return fake_run


def test_jar_command_uses_sandbox_profile_and_no_metadata(tmp_path: Path) -> None:
    cmd = rp.build_command("jar", tmp_path / "a.puml", tmp_path / "out")
    assert "-DPLANTUML_SECURITY_PROFILE=SANDBOX" in cmd
    assert "-nometadata" in cmd
    assert cmd[0] == "java"


def test_docker_command_is_sandboxed(tmp_path: Path) -> None:
    cmd = rp.build_command("docker", tmp_path / "a.puml", tmp_path / "out")
    assert "--network=none" in cmd
    assert "PLANTUML_SECURITY_PROFILE=SANDBOX" in cmd
    assert any(c.endswith(":/src:ro") for c in cmd)  # sources mounted read-only


def test_include_is_rejected_before_any_process_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "evil.puml"
    src.write_text("@startuml\n!include /etc/passwd\n@enduml\n")
    fake = fake_run_factory()
    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(PumlSecurityError):
        rp.render_one(src, tmp_path / "out", "jar")
    assert fake.calls == []


def test_render_one_success_and_validates_png(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "a.puml"
    src.write_text("@startuml\n[*] --> A\n@enduml\n")
    monkeypatch.setattr(subprocess, "run", fake_run_factory())
    assert rp.render_one(src, tmp_path / "out", "jar").read_bytes().startswith(rp.PNG_MAGIC)

    monkeypatch.setattr(subprocess, "run", fake_run_factory(png=b"<html>not a png"))
    with pytest.raises(rp.RenderError, match="not a PNG"):
        rp.render_one(src, tmp_path / "out2", "jar")

    monkeypatch.setattr(subprocess, "run", fake_run_factory(returncode=1))
    with pytest.raises(rp.RenderError, match="render failed"):
        rp.render_one(src, tmp_path / "out3", "jar")


def test_engine_selection_errors_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.delenv("PLANTUML_JAR", raising=False)
    with pytest.raises(rp.RenderError, match="no PlantUML engine"):
        rp.pick_engine("auto")


def test_output_dir_is_sibling_png_folder_and_check_mode_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    puml = tmp_path / "files" / "puml"
    puml.mkdir(parents=True)
    (puml / "x.puml").write_text("@startuml\n[*] --> A\n@enduml\n")
    monkeypatch.setattr(subprocess, "run", fake_run_factory())
    monkeypatch.setattr(rp, "pick_engine", lambda _e: "jar")
    assert rp.main([str(tmp_path), "--check"]) == 0
    assert not (tmp_path / "files" / "png").exists()
    assert rp.main([str(tmp_path)]) == 0
    assert (tmp_path / "files" / "png" / "x.png").exists()


def test_every_committed_puml_passes_the_security_scan() -> None:
    from specwright.ingest.puml.security import assert_safe

    root = Path(__file__).resolve().parents[2]
    found = [*root.glob("bench/corpus/**/*.puml"), *root.glob("evals/fixtures/puml/[!e]*.puml")]
    assert found, "expected at least the seed diagram"
    for p in found:
        assert_safe(p.read_text(encoding="utf-8"), name=str(p))


def test_tools_run_as_modules_from_the_repo_root() -> None:
    """CI/Make invoke `python -m bench.tools.*`; running by file path breaks the `bench` import."""
    import sys

    root = Path(__file__).resolve().parents[2]
    for mod in ("bench.tools.render_puml", "bench.tools.fetch_plantuml"):
        proc = subprocess.run(  # noqa: S603
            [sys.executable, "-m", mod, "--help"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
