"""``python -m evals.gold_check``: validate every gold file and report draft vs final counts."""

from __future__ import annotations

import sys

from evals.gold import FILES, validate_gold


def main() -> int:
    ok = True
    for name, model in FILES.items():
        try:
            final, draft = validate_gold(name, model)
        except Exception as exc:
            print(f"FAIL {name}: {exc}")
            ok = False
            continue
        print(f"ok   {name}: {final} final, {draft} draft")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
