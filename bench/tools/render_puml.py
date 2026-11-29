"""Render PlantUML sources to PNG, safely.

    python bench/tools/render_puml.py bench/corpus [--engine auto|jar|docker] [--check]

* Every source is scanned first (``!include*`` / ``!import`` / remote refs are rejected).
* Rendering runs with ``PLANTUML_SECURITY_PROFILE=SANDBOX`` (no file reads, no network).
* PNG metadata is disabled (``-nometadata``) so output does not embed the source and is stable.
* ``--check`` renders into a temp dir and verifies each result is a real PNG, writing nothing
  into the corpus (used by CI).
* Output goes to a sibling ``png/`` directory: ``.../files/puml/x.puml`` -> ``.../files/png/x.png``.

Engines: ``jar`` (needs Java; jar from ``make plantuml-jar`` or $PLANTUML_JAR) or ``docker``
(image ``plantuml/plantuml``). ``auto`` prefers the jar. State diagrams normally need Graphviz;
the corpus seeds use ``!pragma layout smetana`` (pure Java) so no Graphviz install is required.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bench.tools.fetch_plantuml import jar_path
from specwright.ingest.puml.security import SANDBOX_PROFILE, assert_safe

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
DEFAULT_VERSION = os.environ.get("PLANTUML_VERSION", "1.2026.10")
DOCKER_IMAGE = "plantuml/plantuml:1.2026.10"


class RenderError(RuntimeError):
    pass


def find_sources(root: Path) -> list[Path]:
    return sorted(root.rglob("*.puml")) if root.is_dir() else [root]


def pick_engine(requested: str) -> str:
    has_jar = bool(os.environ.get("PLANTUML_JAR")) or jar_path(DEFAULT_VERSION).exists()
    if requested == "jar" or (requested == "auto" and has_jar and shutil.which("java")):
        return "jar"
    if requested in ("docker", "auto") and shutil.which("docker"):
        return "docker"
    raise RenderError(
        "no PlantUML engine: run `make plantuml-jar` (needs Java) or install Docker "
        "(then use --engine docker)"
    )


def build_command(engine: str, src: Path, out_dir: Path) -> list[str]:
    if engine == "jar":
        jar = Path(os.environ.get("PLANTUML_JAR") or jar_path(DEFAULT_VERSION))
        return [
            "java",
            "-Djava.awt.headless=true",
            f"-DPLANTUML_SECURITY_PROFILE={SANDBOX_PROFILE}",
            "-jar",
            str(jar),
            "-tpng",
            "-nometadata",
            "-o",
            str(out_dir.resolve()),
            str(src.resolve()),
        ]
    return [
        "docker",
        "run",
        "--rm",
        "--network=none",
        "-e",
        f"PLANTUML_SECURITY_PROFILE={SANDBOX_PROFILE}",
        "-v",
        f"{src.parent.resolve()}:/src:ro",
        "-v",
        f"{out_dir.resolve()}:/out",
        DOCKER_IMAGE,
        "-tpng",
        "-nometadata",
        "-o",
        "/out",
        f"/src/{src.name}",
    ]


def render_one(src: Path, out_dir: Path, engine: str) -> Path:
    assert_safe(src.read_text(encoding="utf-8"), name=str(src))
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        build_command(engine, src, out_dir),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    png = out_dir / f"{src.stem}.png"
    if proc.returncode != 0 or not png.exists():
        raise RenderError(f"{src}: render failed ({proc.returncode}): {proc.stderr.strip()[:400]}")
    if not png.read_bytes().startswith(PNG_MAGIC):
        raise RenderError(f"{src}: output is not a PNG")
    return png


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--engine", choices=["auto", "jar", "docker"], default="auto")
    ap.add_argument("--check", action="store_true", help="render to a temp dir, write nothing")
    args = ap.parse_args(argv)

    sources = find_sources(args.path)
    if not sources:
        print(f"no .puml files under {args.path}")
        return 0
    engine = pick_engine(args.engine)
    print(f"engine={engine} sources={len(sources)}")
    with tempfile.TemporaryDirectory() as tmp:
        for src in sources:
            out = Path(tmp) if args.check else src.parent.parent / "png"
            png = render_one(src, out, engine)
            print(f"ok {src} -> {'(checked)' if args.check else png}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RenderError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
