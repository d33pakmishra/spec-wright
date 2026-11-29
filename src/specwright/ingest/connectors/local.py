"""Local-folder connector: globs, ``.specwrightignore``, never follows symlinks out of the root."""

from __future__ import annotations

import fnmatch
import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from specwright.ingest.types import RawDocument

DEFAULT_EXCLUDE_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".mypy_cache", ".cache"}
MAX_FILE_BYTES = 25 * 1024 * 1024
MIME = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".puml": "text/x-plantuml",
    ".plantuml": "text/x-plantuml",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".json": "application/json",
    ".html": "text/html",
    ".htm": "text/html",
    ".xml": "application/xml",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".feature": "text/x-gherkin",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def load_ignore(root: Path) -> list[str]:
    f = root / ".specwrightignore"
    if not f.is_file():
        return []
    return [
        ln.strip()
        for ln in f.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith("#")
    ]


def is_ignored(rel: str, patterns: list[str]) -> bool:
    """gitignore-lite: ``dir/`` matches a directory prefix, others fnmatch the path or basename."""
    for pat in patterns:
        if pat.endswith("/") and (rel.startswith(pat) or f"/{pat}" in f"/{rel}"):
            return True
        if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel.rsplit("/", 1)[-1], pat):
            return True
    return False


class LocalFolderConnector:
    def __init__(self, root: Path | str, include: list[str] | None = None) -> None:
        self.root = Path(root).resolve()
        self.include = include or ["**/*"]
        self.skipped: list[str] = []

    def fetch(self) -> Iterator[RawDocument]:
        patterns = load_ignore(self.root)
        seen: set[Path] = set()
        for glob in self.include:
            for path in sorted(self.root.glob(glob)):
                if path in seen or not path.is_file():
                    continue
                seen.add(path)
                rel = path.relative_to(self.root).as_posix()
                if DEFAULT_EXCLUDE_DIRS & set(path.relative_to(self.root).parts[:-1]) or is_ignored(
                    rel, patterns
                ):
                    continue
                real = path.resolve()
                if not real.is_relative_to(self.root):  # symlink pointing outside the root
                    self.skipped.append(f"{rel}: symlink escapes root")
                    continue
                if real.stat().st_size > MAX_FILE_BYTES:
                    self.skipped.append(f"{rel}: larger than {MAX_FILE_BYTES} bytes")
                    continue
                data = real.read_bytes()
                yield RawDocument(
                    uri=rel,
                    data=data,
                    mime=MIME.get(path.suffix.lower(), "application/octet-stream"),
                    version="sha256:" + hashlib.sha256(data).hexdigest(),
                    fetched_at=datetime.now(UTC),
                )
