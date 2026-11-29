from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from specwright.interfaces.cli import app

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


def test_version() -> None:
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == "0.0.1"


def test_doctor_flags_missing_keys_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    result = CliRunner().invoke(
        app,
        ["doctor", "--config", str(ROOT / "models.yaml"), "--profile", "frontier"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 1  # not usable yet
    assert "MISSING ANTHROPIC_API_KEY" in result.stdout


def test_doctor_local_profile_needs_no_keys() -> None:
    result = CliRunner().invoke(
        app,
        ["doctor", "--config", str(ROOT / "models.yaml"), "--profile", "local"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0
    assert "ollama/qwen2.5:14b" in result.stdout
