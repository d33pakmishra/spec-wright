from __future__ import annotations

import hashlib
import time
import urllib.error
from pathlib import Path

import pytest
from bench.tools import fetch_plantuml as fp

JAR = b"fake-jar-bytes"


def http404() -> urllib.error.HTTPError:
    return urllib.error.HTTPError("u", 404, "nf", None, None)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _fast(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    monkeypatch.setattr(fp, "TOOLS_DIR", tmp_path)


def serve(monkeypatch: pytest.MonkeyPatch, checksum: dict[str, list[object]]) -> None:
    """checksum[ext] is a script of responses (bytes or exception) consumed per request."""

    def fake_get(url: str) -> bytes:
        if url.endswith(".jar"):
            return JAR
        ext = url.rsplit(".", 1)[1]
        item = checksum[ext].pop(0)
        if isinstance(item, Exception):
            raise item
        assert isinstance(item, bytes)
        return item

    monkeypatch.setattr(fp, "_get", fake_get)


def test_retries_sporadic_404_on_checksum_and_verifies_sha256(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    good = hashlib.sha256(JAR).hexdigest().encode()
    serve(monkeypatch, {"sha256": [http404(), http404(), good + b"  file"]})
    assert fp.fetch("1.0").read_bytes() == JAR


def test_falls_back_to_sha1_when_sha256_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    good = hashlib.sha1(JAR, usedforsecurity=False).hexdigest().encode()
    serve(monkeypatch, {"sha256": [http404()] * 5, "sha1": [good]})
    assert fp.fetch("1.0").exists()


def test_checksum_mismatch_refuses_to_write_the_jar(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    serve(monkeypatch, {"sha256": [b"0" * 64]})
    with pytest.raises(SystemExit, match="mismatch"):
        fp.fetch("1.0")
    assert not fp.jar_path("1.0").exists()


def test_no_checksum_at_all_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, {"sha256": [http404()] * 5, "sha1": [http404()] * 5})
    with pytest.raises(SystemExit, match="could not fetch a published checksum"):
        fp.fetch("1.0")
