"""Download a pinned PlantUML jar from Maven Central and verify its published sha1.

    python bench/tools/fetch_plantuml.py --version 1.2025.4

The jar lands in ``bench/.tools/`` (gitignored). Rendering never downloads anything by itself."""

from __future__ import annotations

import argparse
import hashlib
import sys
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


def fetch(version: str) -> Path:
    dest = jar_path(version)
    jar = _get(f"{BASE}/{version}/plantuml-{version}.jar")
    expected = _get(f"{BASE}/{version}/plantuml-{version}.jar.sha1").decode().split()[0].strip()
    actual = hashlib.sha1(jar, usedforsecurity=False).hexdigest()
    if actual != expected:
        raise SystemExit(f"sha1 mismatch for plantuml {version}: {actual} != {expected}")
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
