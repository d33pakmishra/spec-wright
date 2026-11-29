"""Eval runner: ``python -m evals.run --suite smoke``.

Each suite is a module in ``evals/suites`` exposing ``run(config) -> EvalResult``. Results go to
``evals/results/<run_id>/{<suite>.jsonl,summary.json}``. Exit code 1 if a gated metric regresses
below ``evals/thresholds.yaml``. Smoke is deterministic and never calls a live model."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from evals.splits import require_test_split_permission
from evals.types import EvalResult

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
PROVENANCE = ROOT.parent / "bench" / "corpus" / "provenance.yaml"
SUITE_GROUPS: dict[str, list[str]] = {
    "smoke": [
        "puml_parse",
        "puml_synthetic",
        "retrieval_synthetic",
        "ingest_synthetic",
        "image_synthetic",
    ],
    "full": [
        "puml_parse",
        "puml_synthetic",
        "retrieval_synthetic",
        "ingest_synthetic",
        "image_synthetic",
    ],
}


def check_thresholds(
    results: list[EvalResult], thresholds: dict[str, dict[str, float]]
) -> list[str]:
    """Return human-readable failures. Non-deterministic metrics never gate."""
    failures: list[str] = []
    for key, rule in thresholds.items():
        suite, _, metric = key.partition(".")
        found = next((r for r in results if r.suite == suite), None)
        if found is None or metric not in found.metrics:
            failures.append(f"{key}: metric missing")
            continue
        mv = found.metrics[metric]
        if mv.n == 0:
            failures.append(f"{key}: evaluated 0 items: a gate must not pass on no data")
        elif not mv.deterministic:
            failures.append(f"{key}: non-deterministic metrics may not gate CI")
        elif "min" in rule and mv.value < rule["min"]:
            failures.append(f"{key}: {mv.value:.4f} < min {rule['min']}")
        elif "max" in rule and mv.value > rule["max"]:
            failures.append(f"{key}: {mv.value:.4f} > max {rule['max']}")
    return failures


def run_suites(group: str, run_id: str, out_dir: Path, split: str = "dev") -> list[EvalResult]:
    results: list[EvalResult] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in SUITE_GROUPS[group]:
        mod = importlib.import_module(f"evals.suites.{name}")
        res: EvalResult = mod.run({"split": split})
        results.append(res)
        with (out_dir / f"{res.suite}.jsonl").open("w", encoding="utf-8") as fh:
            for item in res.per_item:
                fh.write(json.dumps(item, sort_keys=True) + "\n")
    return results


def summarize(
    results: list[EvalResult], run_id: str, group: str, failures: list[str]
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "group": group,
        "created": datetime.now(UTC).isoformat(),
        "passed": not failures,
        "failures": failures,
        "suites": {
            r.suite: {k: v.model_dump(exclude_none=True) for k, v in r.metrics.items()}
            for r in results
        },
        "meta": {r.suite: r.meta for r in results},
        "corpus_provenance": yaml.safe_load(PROVENANCE.read_text(encoding="utf-8")),
    }


def format_table(summary: dict[str, Any]) -> str:
    lines = ["| metric | value | k/n | 95% CI |", "|---|---|---|---|"]
    for suite, metrics in summary["suites"].items():
        for name, m in metrics.items():
            kn = f"{m['k']}/{m['n']}" if "k" in m and "n" in m else ""
            ci = f"[{m['ci_low']:.2f}, {m['ci_high']:.2f}]" if "ci_low" in m else ""
            lines.append(f"| {suite}.{name} | {m['value']:.4f} | {kn} | {ci} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="evals.run")
    ap.add_argument("--suite", choices=sorted(SUITE_GROUPS), default="smoke")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--split", choices=["dev", "test"], default="dev")
    ap.add_argument("--allow-test-split", action="store_true")
    ap.add_argument("--reason", default=None, help="why the held-out split is being run")
    args = ap.parse_args(argv)

    run_id = args.run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    if args.split == "test":
        require_test_split_permission(
            allowed=args.allow_test_split, reason=args.reason, suite=args.suite, run_id=run_id
        )

    out_dir = RESULTS / run_id
    results = run_suites(args.suite, run_id, out_dir, args.split)
    thresholds = (yaml.safe_load((ROOT / "thresholds.yaml").read_text()) or {}).get(args.suite, {})
    failures = check_thresholds(results, thresholds)
    summary = summarize(results, run_id, args.suite, failures)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(format_table(summary))
    print(f"\ncaveat: {summary['corpus_provenance']['required_caveat'].strip()}")
    print(f"\nwrote {out_dir}/summary.json")
    for f in failures:
        print(f"GATE FAIL: {f}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
