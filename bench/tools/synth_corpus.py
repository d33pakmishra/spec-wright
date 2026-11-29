"""Write a deterministic multi-format synthetic corpus to ``bench/synthetic/`` (gitignored).

    python -m bench.tools.synth_corpus [--out bench/synthetic] [--seed 0]

Derived from the v1 draft corpus, never by an LLM. Everything is SYNTHETIC: it exercises every
parser end to end (Confluence export with images, DOCX, XLSX/CSV/Gherkin suites). A manifest records
the generator version, the seed and the seeded-issue ground truth for the future audit eval."""

from __future__ import annotations

import argparse
import csv
import io
import json
import shutil
from pathlib import Path

from bench.tools.synth import GENERATOR_VERSION
from bench.tools.synth.confluence import md_to_confluence_html, page_id_for
from bench.tools.synth.docs import (
    make_existing_tests,
    rows_from_tests,
    to_gherkin,
    write_docx,
    write_xlsx,
)
from specwright.ingest.parsers.markdown import split_front_matter
from specwright.ingest.parsers.openapi import parse_openapi
from specwright.ingest.types import RawDocument

ROOT = Path(__file__).resolve().parents[2]
V1 = ROOT / "bench" / "corpus" / "v1" / "files"


def build(out: Path, seed: int = 0) -> dict[str, object]:
    if out.exists():
        shutil.rmtree(out)
    conf, files = out / "confluence", out / "files"
    conf.mkdir(parents=True)
    files.mkdir(parents=True)
    pages = sorted((V1 / "md").glob("*.md"))
    pngs = sorted((V1 / "png").glob("*.png"))
    for md in pages:
        html = md_to_confluence_html(md.read_text(encoding="utf-8"), md.stem)
        if md.stem == "payments" and pngs:  # attach the rendered diagrams to a page
            pid = page_id_for(md.stem)
            att = "".join(
                f'<p><img src="attachments/{pid}/{p.name}" alt="{p.stem}"></p>' for p in pngs
            )
            html = html.replace(
                "</div></div></div></body>", f"<h2>Diagrams</h2>{att}</div></div></div></body>", 1
            )
            (conf / "attachments" / pid).mkdir(parents=True, exist_ok=True)
            for p in pngs:
                shutil.copy(p, conf / "attachments" / pid / p.name)
        (conf / f"{md.stem}.html").write_text(html, encoding="utf-8")
    # DOCX built from two real pages
    for stem in ("prd", "returns"):
        _, body = split_front_matter((V1 / "md" / f"{stem}.md").read_text(encoding="utf-8"))
        blocks: list[tuple[str, object]] = []
        for line in body.splitlines():
            s = line.strip()
            if s.startswith("#"):
                blocks.append((f"h{min(s.count('#', 0, 4), 3)}", s.lstrip("# ")))
            elif s.startswith(("- ", "* ")):
                blocks.append(("li", s[2:]))
            elif s and not s.startswith(("|", ">")):
                blocks.append(("p", s))
        blocks.append(("hidden", f"ZX-CANARY-DOCX-{stem.upper()}"))
        (files / f"{stem}.docx").write_bytes(write_docx(blocks, title=stem.title()))
    spec = V1 / "openapi" / "shopnova.openapi.yaml"
    ops = parse_openapi(
        RawDocument(uri=spec.name, data=spec.read_bytes(), mime="y", version="v")
    ).api_ops
    tests, manifest = make_existing_tests(ops, seed=seed)
    (files / "existing_tests.xlsx").write_bytes(
        write_xlsx({"Cases": rows_from_tests(tests)}, shared_strings=True)
    )
    buf = io.StringIO()
    csv.writer(buf).writerows(rows_from_tests(tests))
    (files / "existing_tests.csv").write_text(buf.getvalue(), encoding="utf-8")
    (files / "existing_tests.feature").write_text(to_gherkin(tests), encoding="utf-8")
    info: dict[str, object] = {
        "synthetic": True,
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "pages": len(pages),
        "attachments": len(pngs),
        "tests": len(tests),
        "seeded_issues_ground_truth": {
            "duplicates": manifest.duplicates,
            "stale": manifest.stale,
            "vague": manifest.vague,
            "uncovered_operations": manifest.uncovered_operations,
        },
    }
    (out / "manifest.json").write_text(
        json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return info


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "bench" / "synthetic")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args(argv)
    info = build(args.out, args.seed)
    print(f"wrote {args.out}: {info['pages']} pages, {info['tests']} tests, seed {info['seed']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
