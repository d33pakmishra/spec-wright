"""JSON-schema export of the canonical models into ``schemas/`` (committed, CI-checked)."""

from __future__ import annotations

import json
from pathlib import Path

from specwright.core.models import EXPORTED_MODELS


def schema_for(model: type) -> str:
    """Deterministic JSON text for one model's schema."""
    schema = model.model_json_schema()  # type: ignore[attr-defined]
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def export_json_schemas(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for model in EXPORTED_MODELS:
        path = out_dir / f"{model.__name__}.schema.json"
        path.write_text(schema_for(model), encoding="utf-8")
        written.append(path)
    return written


def main() -> None:  # pragma: no cover - thin CLI wrapper used by `make schemas`
    root = Path(__file__).resolve().parents[3]
    for p in export_json_schemas(root / "schemas"):
        print(p.relative_to(root))


if __name__ == "__main__":  # pragma: no cover
    main()
