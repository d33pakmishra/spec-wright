"""Parser registry: choose a parser by extension/content. Unknown formats are skipped *loudly*."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath

import yaml

from specwright.ingest.parsers.confluence import parse_confluence_html
from specwright.ingest.parsers.markdown import parse_markdown
from specwright.ingest.parsers.openapi import parse_openapi
from specwright.ingest.parsers.puml import parse_puml
from specwright.ingest.types import ParsedDocument, RawDocument

Parser = Callable[[RawDocument], ParsedDocument]


class Unsupported(Exception):
    """No parser for this document (not an error: it is reported in the ingest log)."""


def _looks_like_openapi(raw: RawDocument) -> bool:
    head = raw.data[:4096].decode("utf-8", errors="ignore")
    if "openapi" not in head and "swagger" not in head:
        return False
    try:
        doc = yaml.safe_load(raw.data.decode("utf-8", errors="replace"))
    except yaml.YAMLError:
        return False
    return isinstance(doc, dict) and ("openapi" in doc or "swagger" in doc)


PARSERS: dict[str, Parser] = {
    ".md": parse_markdown,
    ".markdown": parse_markdown,
    ".puml": parse_puml,
    ".plantuml": parse_puml,
    ".html": parse_confluence_html,
    ".htm": parse_confluence_html,
}


def parse_document(raw: RawDocument) -> ParsedDocument:
    suffix = PurePosixPath(raw.uri).suffix.lower()
    if suffix in PARSERS:
        return PARSERS[suffix](raw)
    if suffix in {".yaml", ".yml", ".json"}:
        if _looks_like_openapi(raw):
            return parse_openapi(raw)
        raise Unsupported(f"{raw.uri}: YAML/JSON that is not an OpenAPI document")
    raise Unsupported(f"{raw.uri}: no parser for {suffix or 'files without extension'}")
