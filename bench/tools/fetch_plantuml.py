"""Download a pinned PlantUML jar from Maven Central and verify its published sha256 (sha1 fallback).

    python bench/tools/fetch_plantuml.py --version 1.2025.4

The jar lands in ``bench/.tools/`` (gitignored). Rendering never downloads anything by itself."""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://repo1.maven.org/maven2/net/sourceforge/plantuml/plantuml"
TOOLS_DIR = Path(__file__).resolve().parents[1] / ".tools"


def jar_path(version: str) -> Path:
    return TOOLS_DIR / f"plantuml-{version}.jar"


def _get(url: str) -> bytes:
    if not url.startswith("https://"):
        raise ValueError("https only")
    with urllib.request.urlopen(url, timeout=120) as resp:  # noqa: S310 - https enforced above
        data: bytes = resp.read()
    return data


def _get_retry(url: str, attempts: int = 5) -> bytes:
    """Maven Central behind some CDNs/proxies returns sporadic 404s for checksum files."""
    last: Exception | None = None
    for n in range(attempts):
        try:
            return _get(url)
        except urllib.error.HTTPError as exc:
            last = exc
            time.sleep(0.5 * (n + 1))
    assert last is not None
    raise last


def _expected_digest(base: str) -> tuple[str, str]:
    """Published checksum, strongest first: ``(algorithm, hex digest)``."""
    last: Exception | None = None
    for algo in ("sha256", "sha1"):
        try:
            return algo, _get_retry(f"{base}.{algo}").decode().split()[0].strip().lower()
        except urllib.error.HTTPError as exc:
            last = exc
    assert last is not None
    raise SystemExit(f"could not fetch a published checksum for {base}: {last}")


def fetch(version: str) -> Path:
    dest = jar_path(version)
    base = f"{BASE}/{version}/plantuml-{version}.jar"
    jar = _get_retry(base)
    algo, expected = _expected_digest(base)
    actual = hashlib.new(algo, jar, usedforsecurity=False).hexdigest()
    if actual != expected:
        raise SystemExit(f"{algo} mismatch for plantuml {version}: {actual} != {expected}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(jar)
    return dest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    args = ap.parse_args(argv)
    print(fetch(args.version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
