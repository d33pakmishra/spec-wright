"""Structure-aware chunking (PLAN §5.4): split at block boundaries inside a section, keep tables
and code whole where possible, target 300-800 tokens, 10% overlap only when a single prose block
must be split. Each chunk's text equals ``doc.text[span]`` so quotes can be verified exactly."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from specwright.core.fingerprint import content_hash
from specwright.core.models import Artifact, Chunk, SourceRef
from specwright.ingest.types import Section

TARGET_TOKENS = 600
MAX_TOKENS = 800
OVERLAP = 0.10
_SENT = re.compile(r"(?<=[.!?])\s+")


def estimate_tokens(text: str) -> int:
    """Cheap, slightly pessimistic token estimate (words x 1.3)."""
    return int(len(text.split()) * 1.3) + 1


@dataclass(frozen=True)
class Block:
    kind: Literal["text", "table", "code"]
    start: int
    end: int


def _make_chunk(
    artifact: Artifact,
    section: Section,
    n: int,
    text: str,
    span: tuple[int, int],
    modality: Literal["text", "table", "diagram", "image_desc", "api_op", "test"],
) -> Chunk:
    return Chunk(
        id=f"{artifact.id}#{section.id}#{n:03d}",
        artifact_id=artifact.id,
        section_path=section.path,
        text=text,
        modality=modality,
        content_hash=content_hash(text),
        source_ref=SourceRef(
            artifact_id=artifact.id,
            artifact_version=artifact.version,
            section_id=section.id,
            span=span,
            quote=" ".join(text.split())[:200] or None,
        ),
    )


def _split_prose(text: str, start: int) -> list[tuple[str, int, int]]:
    """Split one oversized prose block by sentences with ~10% overlap. Returns (text, s, e)."""
    sents = [(m.start(), m.end()) for m in re.finditer(r"\S[^.!?]*(?:[.!?]+|$)", text)]
    if not sents:
        return [(text, start, start + len(text))]
    out: list[tuple[str, int, int]] = []
    cur: list[tuple[int, int]] = []
    tokens = 0
    for s, e in sents:
        t = estimate_tokens(text[s:e])
        if cur and tokens + t > TARGET_TOKENS:
            out.append((text[cur[0][0] : cur[-1][1]], start + cur[0][0], start + cur[-1][1]))
            keep = max(1, int(len(cur) * OVERLAP))
            cur = cur[-keep:]
            tokens = sum(estimate_tokens(text[a:b]) for a, b in cur)
        cur.append((s, e))
        tokens += t
    if cur:
        out.append((text[cur[0][0] : cur[-1][1]], start + cur[0][0], start + cur[-1][1]))
    return out


def _split_table(text: str, start: int) -> list[tuple[str, int, int]]:
    """Split an oversized table by rows, repeating the header (2 lines) in each piece."""
    lines = text.split("\n")
    if len(lines) <= 3:
        return [(text, start, start + len(text))]
    header, rows = lines[:2], lines[2:]
    offs = []
    pos = start + len(lines[0]) + 1 + len(lines[1]) + 1
    for ln in rows:
        offs.append((pos, pos + len(ln)))
        pos += len(ln) + 1
    out: list[tuple[str, int, int]] = []
    cur: list[int] = []
    tokens = estimate_tokens("\n".join(header))
    for i, ln in enumerate(rows):
        t = estimate_tokens(ln)
        if cur and tokens + t > TARGET_TOKENS:
            body = "\n".join([*header, *(rows[j] for j in cur)])
            out.append((body, offs[cur[0]][0], offs[cur[-1]][1]))
            cur, tokens = [], estimate_tokens("\n".join(header))
        cur.append(i)
        tokens += t
    if cur:
        body = "\n".join([*header, *(rows[j] for j in cur)])
        out.append((body, offs[cur[0]][0], offs[cur[-1]][1]))
    return out


def chunk_section(
    artifact: Artifact, section: Section, doc_text: str, blocks: list[Block]
) -> list[Chunk]:
    mine = [b for b in blocks if section.start <= b.start < section.end]
    chunks: list[Chunk] = []
    pending: list[Block] = []

    def flush() -> None:
        if not pending:
            return
        s, e = pending[0].start, pending[-1].end
        body = doc_text[s:e]
        lines = [ln for ln in body.splitlines() if ln.strip()]
        heading_only = len(lines) == 1 and lines[0].lstrip().startswith("#")
        if body.strip() and not heading_only:  # the heading already lives in section_path
            chunks.append(
                _make_chunk(artifact, section, len(chunks) + 1, body.strip("\n"), (s, e), "text")
            )
        pending.clear()

    def pending_tokens() -> int:
        return estimate_tokens(doc_text[pending[0].start : pending[-1].end]) if pending else 0

    for blk in mine:
        body = doc_text[blk.start : blk.end]
        if blk.kind == "table":
            flush()
            pieces = (
                _split_table(body, blk.start)
                if estimate_tokens(body) > MAX_TOKENS
                else [(body, blk.start, blk.end)]
            )
            for txt, s, e in pieces:
                if txt.endswith("\n"):  # unsplit table: the block includes its trailing newline
                    txt = txt.rstrip("\n")
                    e = s + len(txt)
                chunks.append(_make_chunk(artifact, section, len(chunks) + 1, txt, (s, e), "table"))
            continue
        if estimate_tokens(body) > MAX_TOKENS and blk.kind == "text":
            flush()
            for txt, s, e in _split_prose(body, blk.start):
                chunks.append(_make_chunk(artifact, section, len(chunks) + 1, txt, (s, e), "text"))
            continue
        if pending and pending_tokens() + estimate_tokens(body) > TARGET_TOKENS:
            flush()
        pending.append(blk)
    flush()
    return chunks
