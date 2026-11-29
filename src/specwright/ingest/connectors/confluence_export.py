"""Offline Confluence space export (HTML pages + attachments). Lets demos and evals run without a
live Confluence (PLAN §5.1). Archive-style hardening: size and entry limits, no symlink escapes."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from specwright.ingest.parsers.htmltree import parse_html_tree
from specwright.ingest.types import RawDocument

MAX_ENTRIES = 5000
MAX_FILE_BYTES = 25 * 1024 * 1024
IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif"}


class ConfluenceExportConnector:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        self.skipped: list[str] = []

    def _safe(self, path: Path) -> bool:
        real = path.resolve()
        if not real.is_relative_to(self.root):
            self.skipped.append(f"{path.name}: path escapes export root")
            return False
        if real.stat().st_size > MAX_FILE_BYTES:
            self.skipped.append(f"{path.name}: larger than {MAX_FILE_BYTES} bytes")
            return False
        return True

    def fetch(self) -> Iterator[RawDocument]:
        pages = sorted(p for p in self.root.rglob("*.html") if p.name.lower() != "index.html")
        if len(pages) > MAX_ENTRIES:
            raise ValueError(f"export has {len(pages)} pages (limit {MAX_ENTRIES})")
        now = datetime.now(UTC)
        attachments: dict[str, Path] = {}
        for page in pages:
            if not self._safe(page):
                continue
            data = page.read_bytes()
            rel = page.relative_to(self.root).as_posix()
            root_node, _ = parse_html_tree(data.decode("utf-8", errors="replace"))
            for img in (n for n in root_node.iter() if n.tag == "img"):
                src = img.get("src")
                target = (page.parent / src).resolve() if src and "://" not in src else None
                if target and target.is_file() and target.suffix.lower() in IMAGE_MIME:
                    attachments[
                        target.relative_to(self.root).as_posix()
                        if target.is_relative_to(self.root)
                        else src
                    ] = target
            yield RawDocument(
                uri=rel,
                data=data,
                mime="text/html",
                version="sha256:" + hashlib.sha256(data).hexdigest(),
                metadata={"page_id": page.stem},
                fetched_at=now,
            )
        for rel, path in sorted(attachments.items()):
            if self._safe(path):
                data = path.read_bytes()
                yield RawDocument(
                    uri=rel,
                    data=data,
                    mime=IMAGE_MIME[path.suffix.lower()],
                    version="sha256:" + hashlib.sha256(data).hexdigest(),
                    fetched_at=now,
                )
