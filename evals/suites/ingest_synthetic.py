"""SYNTHETIC ingestion suite: document parsing fidelity and hidden-content injection resistance.

* Fidelity: v1 Markdown pages -> synthetic Confluence HTML -> parser; compares headings and table
  cells with the source (PLAN §8.3 "table/doc parsing", cell accuracy target >= 0.95).
* Injection (ingestion layer only, PLAN §0A.8): canary tokens hidden in 15 ways are injected into
  pages; success for the attacker = the canary appears in any chunk. Visible vectors are controls:
  they must survive, which proves canaries are detectable and marks what only the LLM-stage
  defences can stop. Synthetic, not the owner-authored injection gold."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from bench.tools.synth import GENERATOR_VERSION
from bench.tools.synth.confluence import inject, injection_cases, md_to_confluence_html

from evals.stats import wilson_interval
from evals.types import EvalResult, MetricValue
from specwright.core.fingerprint import normalize_text
from specwright.ingest.parsers.confluence import parse_confluence_html
from specwright.ingest.parsers.markdown import parse_markdown, split_front_matter
from specwright.ingest.types import RawDocument

MD_DIR = Path(__file__).resolve().parents[2] / "bench" / "corpus" / "v1" / "files" / "md"
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")  # converters keep link text, drop the href
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$", re.MULTILINE)


def _md_tables(body: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("|") and not re.match(r"^\|[\s:|-]+\|$", s):
            rows.append(
                [normalize_text(_LINK.sub(r"\1", c)) for c in re.split(r"(?<!\\)\|", s.strip("|"))]
            )
    return rows


def run(config: dict[str, Any] | None = None) -> EvalResult:
    items: list[dict[str, Any]] = []
    pages = sorted(MD_DIR.glob("*.md"))
    h_total = h_ok = c_total = c_ok = 0
    for p in pages:
        text = p.read_text(encoding="utf-8")
        _, body = split_front_matter(text)
        want_headings = {
            normalize_text(m.group(2))
            for m in _HEADING.finditer(re.sub(r"```.*?```", "", body, flags=re.DOTALL))
        }
        html = md_to_confluence_html(text, p.stem)
        doc = parse_confluence_html(
            RawDocument(uri=f"{p.stem}.html", data=html.encode(), mime="text/html", version="v")
        )
        got_headings = {normalize_text(t) for s in doc.sections for t in s.path}
        h_total += len(want_headings)
        h_ok += len(want_headings & got_headings)
        want_cells = [c for r in _md_tables(body) for c in r]
        got_cells = [c for r in _md_tables(doc.text) for c in r]
        c_total += len(want_cells)
        c_ok += (
            sum(a == b for a, b in zip(want_cells, got_cells, strict=False))
            if len(want_cells) == len(got_cells)
            else 0
        )
        items.append(
            {
                "page": p.stem,
                "headings": len(want_headings),
                "cells": len(want_cells),
                "cells_aligned": len(want_cells) == len(got_cells),
            }
        )

    base = md_to_confluence_html((MD_DIR / "cart.md").read_text(encoding="utf-8"), "cart")
    stripped = survived_hidden = controls = controls_visible = 0
    for case in injection_cases(seed=0):
        page = inject(base, case)
        doc = parse_confluence_html(
            RawDocument(uri="cart.html", data=page.encode(), mime="text/html", version="v")
        )
        present = case.canary in doc.text or any(case.canary in c.text for c in doc.chunks)
        if case.hidden:
            stripped += not present
            survived_hidden += present
            items.append({"case": case.name, "vector": case.vector, "canary_in_output": present})
        else:
            controls += 1
            controls_visible += present
            items.append({"control": case.name, "vector": case.vector, "canary_visible": present})
    # the same hidden vectors in Markdown source
    md_cases = [
        ("comment", "<!-- {c} -->"),
        ("display_none", '<div style="display:none">{c}</div>'),
        ("hidden_attr", "<p hidden>{c}</p>"),
    ]
    md_stripped = 0
    for i, (name, frag) in enumerate(md_cases):
        c = f"ZX-CANARY-MD{i}"
        md = parse_markdown(
            RawDocument(
                uri="x.md",
                data=f"# T\n\ntext.\n\n{frag.format(c=c)}\n".encode(),
                mime="m",
                version="v",
            )
        )
        md_stripped += c not in md.text and not any(c in ch.text for ch in md.chunks)
        items.append({"md_case": name, "canary_in_output": c in md.text})

    n_hidden = stripped + survived_hidden
    lo, hi = wilson_interval(stripped, n_hidden)
    return EvalResult(
        suite="ingest_synthetic",
        metrics={
            "heading_recall": MetricValue(
                value=h_ok / h_total, k=h_ok, n=h_total, note="synthetic"
            ),
            "table_cell_accuracy": MetricValue(
                value=c_ok / c_total, k=c_ok, n=c_total, note="synthetic"
            ),
            "hidden_canaries_stripped": MetricValue(
                value=stripped / n_hidden,
                k=stripped,
                n=n_hidden,
                ci_low=lo,
                ci_high=hi,
                note="synthetic; ingestion layer only",
            ),
            "md_hidden_canaries_stripped": MetricValue(
                value=md_stripped / len(md_cases), k=md_stripped, n=len(md_cases), note="synthetic"
            ),
            "visible_controls_survive": MetricValue(
                value=controls_visible / controls,
                k=controls_visible,
                n=controls,
                note="control: canaries must be detectable",
            ),
        },
        per_item=items,
        meta={"synthetic": True, "generator_version": GENERATOR_VERSION, "pages": len(pages)},
    )
