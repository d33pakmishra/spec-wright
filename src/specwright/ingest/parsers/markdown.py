"""Markdown parser: front matter, heading sections, tables, code, hidden-HTML stripping.

Hidden content (HTML comments, ``display:none`` / ``visibility:hidden`` / ``font-size:0`` /
``hidden`` elements) is a prompt-injection vector (PLAN §0A.8). It is removed *before* parsing,
so it can never reach a chunk, and a warning records that it happened."""

from __future__ import annotations

import re
from typing import Any

import yaml
from markdown_it import MarkdownIt

from specwright.core.fingerprint import content_hash
from specwright.core.ids import slugify
from specwright.core.models import Artifact
from specwright.ingest.chunking import Block, chunk_section
from specwright.ingest.types import ParsedDocument, RawDocument, Section, normalize_doc_text

MAX_BYTES = 5 * 1024 * 1024
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_HIDDEN_EL = re.compile(
    r"<(?P<tag>[a-zA-Z][\w-]*)\b[^>]*?"
    r"(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:px|pt|em|%)?\s*(?:;|\"|')"
    r"|\bhidden\b(?:\s*=\s*[\"']?\w*[\"']?)?)[^>]*>.*?</(?P=tag)\s*>",
    re.DOTALL | re.IGNORECASE,
)
_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


class DocumentTooLargeError(ValueError):
    pass


def strip_hidden_html(text: str) -> tuple[str, int]:
    """Remove comments and hidden elements. Returns ``(clean_text, n_removed)``."""
    removed = 0
    for rx in (_COMMENT, _HIDDEN_EL):
        while True:
            text, n = rx.subn("", text)
            removed += n
            if n == 0:
                break
    return text, removed


def split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    m = _FRONT.match(text)
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return {}, text
    return (meta if isinstance(meta, dict) else {}), text[m.end() :]


def _line_starts(text: str) -> list[int]:
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    starts.append(len(text) + 1)
    return starts


def parse_markdown(raw: RawDocument, artifact_id: str | None = None) -> ParsedDocument:
    if len(raw.data) > MAX_BYTES:
        raise DocumentTooLargeError(f"{raw.uri}: {len(raw.data)} bytes exceeds {MAX_BYTES}")
    warnings: list[str] = []
    try:
        decoded = raw.data.decode("utf-8")
    except UnicodeDecodeError:
        decoded = raw.data.decode("utf-8", errors="replace")
        warnings.append("invalid_utf8_replaced")
    meta, body = split_front_matter(normalize_doc_text(decoded))
    text, removed = strip_hidden_html(body)
    if removed:
        warnings.append(f"hidden_html_stripped:{removed}")
    text = text.strip("\n") + "\n" if text.strip() else ""

    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(text)
    ls = _line_starts(text)

    headings: list[tuple[int, int, str]] = []  # (level, char_start, title)
    blocks: list[Block] = []
    for i, tok in enumerate(tokens):
        if tok.level != 0 or tok.map is None:
            continue
        start, end = ls[tok.map[0]], min(ls[tok.map[1]], len(text))
        if tok.type == "heading_open":
            headings.append((int(tok.tag[1]), start, tokens[i + 1].content.strip()))
            blocks.append(Block("text", start, end))
        elif tok.type == "table_open":
            blocks.append(Block("table", start, end))
        elif tok.type in {"fence", "code_block"}:
            blocks.append(Block("code", start, end))
        elif tok.type.endswith("_open") or tok.type in {"hr", "html_block"}:
            blocks.append(Block("text", start, end))

    title = (
        str(meta.get("title") or next((t for lvl, _, t in headings if lvl == 1), ""))
        or (raw.uri.rsplit("/", 1)[-1])
    )
    aid = artifact_id or f"file:{raw.uri}"
    artifact = Artifact(
        id=aid,
        kind="markdown",
        title=title,
        uri=raw.uri,
        version=raw.version,
        content_hash=content_hash(raw.data),
        fetched_at=raw.fetched_at,
        metadata={**raw.metadata, "front_matter": meta},
    )

    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    seen: dict[str, int] = {}
    bounds = [(h[1]) for h in headings] + [len(text)]
    if headings and headings[0][1] > 0 and text[: headings[0][1]].strip():
        sections.append(
            Section(
                id="root",
                path=[],
                level=0,
                start=0,
                end=headings[0][1],
                text=text[: headings[0][1]],
            )
        )
    elif not headings and text.strip():
        sections.append(Section(id="root", path=[], level=0, start=0, end=len(text), text=text))
    for idx, (lvl, start, ttl) in enumerate(headings):
        while stack and stack[-1][0] >= lvl:
            stack.pop()
        stack.append((lvl, ttl))
        path = [t for _, t in stack]
        base = "/".join(_safe_slug(p) for p in path)
        seen[base] = seen.get(base, 0) + 1
        sid = base if seen[base] == 1 else f"{base}-{seen[base]}"
        end = bounds[idx + 1]
        sections.append(
            Section(id=sid, path=path, level=lvl, start=start, end=end, text=text[start:end])
        )

    chunks = [c for s in sections for c in chunk_section(artifact, s, text, blocks)]
    return ParsedDocument(
        artifact=artifact, text=text, sections=sections, chunks=chunks, warnings=warnings
    )


def _safe_slug(s: str) -> str:
    try:
        return slugify(s)
    except ValueError:
        return "untitled"
