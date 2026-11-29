"""SYNTHETIC suite: seeded round trip (generate -> render -> parse) plus corpus coverage.

Labelled synthetic: it proves the parser handles the syntax variety it claims to, using graphs the
generator knows exactly. It is NOT benchmark gold and not a headline quality claim (PLAN §0A.2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bench.tools.synth import GENERATOR_VERSION
from bench.tools.synth.puml import random_state_diagram

from evals.metrics.graph import graph_prf
from evals.stats import wilson_interval
from evals.types import EvalResult, MetricValue
from specwright.ingest.puml.parser import parse_puml_source, unsupported_syntax

N_ROUNDTRIP = 200
CORPUS = Path(__file__).resolve().parents[2] / "bench" / "corpus" / "v1" / "files" / "puml"


def run(config: dict[str, Any] | None = None) -> EvalResult:
    items: list[dict[str, Any]] = []
    exact = 0
    tp_e = fp_e = fn_e = 0
    for seed in range(N_ROUNDTRIP):
        src, gold = random_state_diagram(seed)
        pred = parse_puml_source(src, gold.artifact_id)[0]
        _, e = graph_prf(pred, gold)
        tp_e, fp_e, fn_e = tp_e + e.tp, fp_e + e.fp, fn_e + e.fn
        ok = e.fp == 0 and e.fn == 0
        exact += ok
        if not ok:
            items.append({"seed": seed, "edge_f1": e.f1})
    lo, hi = wilson_interval(exact, N_ROUNDTRIP)

    corpus = sorted(CORPUS.glob("*.puml"))
    clean = 0
    for p in corpus:
        graphs = parse_puml_source(p.read_text(encoding="utf-8"), p.name)
        bad = sum(unsupported_syntax(g) for g in graphs)
        clean += bad == 0 and bool(graphs)
        items.append({"corpus_file": p.name, "unsupported": bad})
    clo, chi = wilson_interval(clean, len(corpus))
    return EvalResult(
        suite="puml_synthetic",
        metrics={
            "roundtrip_exact_graphs": MetricValue(
                value=exact / N_ROUNDTRIP,
                k=exact,
                n=N_ROUNDTRIP,
                ci_low=lo,
                ci_high=hi,
                note="synthetic",
            ),
            "roundtrip_edge_f1": MetricValue(
                value=2 * tp_e / (2 * tp_e + fp_e + fn_e) if tp_e + fp_e + fn_e else 1.0,
                k=tp_e,
                n=tp_e + fn_e,
                note="synthetic",
            ),
            "corpus_files_without_unsupported_syntax": MetricValue(
                value=clean / len(corpus) if corpus else 0.0,
                k=clean,
                n=len(corpus),
                ci_low=clo,
                ci_high=chi,
                note="real draft corpus; coverage, not correctness",
            ),
        },
        per_item=items,
        meta={
            "synthetic": True,
            "generator_version": GENERATOR_VERSION,
            "n_roundtrip": N_ROUNDTRIP,
        },
    )
