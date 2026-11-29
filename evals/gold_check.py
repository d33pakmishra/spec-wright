"""``python -m evals.gold_check``: validate every gold file and report draft vs final counts."""

from __future__ import annotations

import sys

from evals.gold import FILES, load_gold


def main() -> int:
    ok = True
    for name, model in FILES.items():
        try:
            everything = load_gold(name, model, include_draft=True)
        except Exception as exc:
            print(f"FAIL {name}: {exc}")
            ok = False
            continue
        final = [i for i in everything if not i.draft]
        print(f"ok   {name}: {len(final)} final, {len(everything) - len(final)} draft")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
