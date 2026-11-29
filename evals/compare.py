"""``python -m evals.compare run_a run_b``: markdown diff table of two summaries (PR comments)."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evals.run import RESULTS


def _flat(summary: Mapping[str, Any]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    suites = summary["suites"]
    assert isinstance(suites, dict)
    for suite, metrics in suites.items():
        for name, m in metrics.items():
            out[f"{suite}.{name}"] = m
    return out


def compare(a: Mapping[str, Any], b: Mapping[str, Any]) -> str:
    fa, fb = _flat(a), _flat(b)
    lines = ["| metric | A | B | delta | note |", "|---|---|---|---|---|"]
    for key in sorted(fa.keys() | fb.keys()):
        ma, mb = fa.get(key), fb.get(key)
        if ma is None or mb is None:
            lines.append(
                f"| {key} | {'-' if ma is None else f'{ma["value"]:.4f}'} | "
                f"{'-' if mb is None else f'{mb["value"]:.4f}'} | | only in one run |"
            )
            continue
        delta = mb["value"] - ma["value"]
        overlap = (
            "ci overlap: no significant difference"
            if all(k in ma and k in mb for k in ("ci_low", "ci_high"))
            and ma["ci_low"] <= mb["ci_high"]
            and mb["ci_low"] <= ma["ci_high"]
            else ""
        )
        lines.append(
            f"| {key} | {ma['value']:.4f} | {mb['value']:.4f} | {delta:+.4f} | {overlap} |"
        )
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m evals.compare RUN_A RUN_B", file=sys.stderr)
        return 2
    runs = [json.loads(Path(RESULTS / r / "summary.json").read_text()) for r in argv]
    print(compare(runs[0], runs[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
