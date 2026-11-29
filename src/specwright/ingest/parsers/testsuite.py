"""Existing test suites -> ``ImportedTest`` records + searchable chunks (PLAN §5.2).

Formats: CSV, XLSX (one row per step, PLAN §7A.6 column layout) and Gherkin ``.feature``.
Imported tests are *not* ``TestCase`` objects: they have no derived IDs or requirement links until
the audit workflow (Phase 4) links them, so they are kept as ``ImportedTest`` with their raw row."""

from __future__ import annotations

import csv
import io
import re
from typing import Any

from specwright.core.fingerprint import content_hash
from specwright.core.ids import slugify
from specwright.core.models import Artifact
from specwright.ingest.chunking import _make_chunk
from specwright.ingest.parsers.markdown import MAX_BYTES, DocumentTooLargeError
from specwright.ingest.parsers.xlsx import read_xlsx
from specwright.ingest.types import (
    ImportedStep,
    ImportedTest,
    ParsedDocument,
    RawDocument,
    Section,
    normalize_doc_text,
)

# canonical field -> accepted header aliases (normalised: lower-case, alnum only)
ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("testid", "id", "tcid", "testcaseid", "key"),
    "title": ("title", "name", "summary", "testname", "testcase"),
    "requirements": ("requirementids", "requirements", "requirement", "reqids", "covers"),
    "priority": ("priority",),
    "type": ("type",),
    "technique": ("technique",),
    "preconditions": ("preconditions", "precondition"),
    "step": ("step", "stepno", "stepnumber"),
    "action": ("action", "steps", "teststep", "stepaction"),
    "expected": ("expectedresult", "expected", "expectedoutcome", "result"),
    "data": ("testdata", "data"),
    "status": ("status",),
}
_NORM = re.compile(r"[^a-z0-9]")
MAX_TESTS = 20_000


def _norm(h: str) -> str:
    return _NORM.sub("", h.lower())


def map_columns(header: list[str], mapping: dict[str, str] | None = None) -> dict[str, int]:
    """Canonical field -> column index. An explicit ``mapping`` (field -> header text) wins."""
    normed = [_norm(h) for h in header]
    out: dict[str, int] = {}
    for field, header_text in (mapping or {}).items():
        if _norm(header_text) in normed:
            out[field] = normed.index(_norm(header_text))
    for field, aliases in ALIASES.items():
        if field in out:
            continue
        for a in aliases:
            if a in normed:
                out[field] = normed.index(a)
                break
    return out


def looks_like_testsuite(header: list[str]) -> bool:
    cols = map_columns(header)
    return "title" in cols and ("action" in cols or "expected" in cols or "id" in cols)


def imported_from_rows(
    rows: list[list[str]], mapping: dict[str, str] | None = None
) -> list[ImportedTest]:
    if not rows:
        return []
    cols = map_columns(rows[0], mapping)
    if "title" not in cols:
        raise ValueError("no title/name column found in the header row")

    def get(row: list[str], f: str) -> str:
        return row[cols[f]].strip() if f in cols and cols[f] < len(row) else ""

    tests: dict[str, ImportedTest] = {}
    order: list[str] = []
    for n, row in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in row):
            continue
        tid = get(row, "id") or f"ROW{n}"
        if tid not in tests:
            if len(tests) >= MAX_TESTS:
                raise ValueError(f"suite exceeds {MAX_TESTS} tests")
            tests[tid] = ImportedTest(
                id=tid,
                title=get(row, "title"),
                priority=get(row, "priority") or None,
                type=get(row, "type") or None,
                technique=get(row, "technique") or None,
                requirement_refs=[
                    r.strip() for r in re.split(r"[,;\s]+", get(row, "requirements")) if r.strip()
                ],
                preconditions=[
                    p.strip() for p in get(row, "preconditions").split(";") if p.strip()
                ],
                status=get(row, "status") or None,
                source_row=n,
            )
            order.append(tid)
        t = tests[tid]
        if get(row, "action") or get(row, "expected"):
            t.steps.append(
                ImportedStep(
                    action=get(row, "action"),
                    expected=get(row, "expected"),
                    data=get(row, "data") or None,
                )
            )
    return [tests[i] for i in order]


# ------------------------------------------------------------------ Gherkin
_TAGS = re.compile(r"@[\w\-.:+]+")


def imported_from_gherkin(text: str) -> list[ImportedTest]:
    tests: list[ImportedTest] = []
    tags: list[str] = []
    cur: ImportedTest | None = None
    background: list[str] = []
    in_background = False
    seen_then = False
    feature = ""
    for n, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            tags += _TAGS.findall(line)
            continue
        m = re.match(r"^(Feature|Scenario Outline|Scenario|Background|Example|Rule):\s*(.*)$", line)
        if m:
            kind, name = m.group(1), m.group(2).strip()
            if kind == "Feature":
                feature = name
            elif kind == "Background":
                in_background, cur = True, None
            elif kind in {"Scenario", "Scenario Outline", "Example"}:
                in_background = False
                cur = ImportedTest(
                    id=f"SC{len(tests) + 1:03d}",
                    title=name,
                    source_row=n,
                    requirement_refs=[t[1:] for t in tags if t[1:].upper().startswith("REQ")],
                    priority=next((t[1:] for t in tags if t[1:] in {"P1", "P2", "P3"}), None),
                    technique=next(
                        (
                            t[1:]
                            for t in tags
                            if t[1:]
                            in {"EP", "BVA", "decision_table", "state_transition", "pairwise"}
                        ),
                        None,
                    ),
                    extra={"feature": feature, "tags": list(tags)},
                )
                cur.preconditions = list(background)
                tests.append(cur)
                tags = []
                seen_then = False
            continue
        sm = re.match(r"^(Given|When|Then|And|But|\*)\s+(.*)$", line)
        if not sm:
            continue
        kw, body = sm.groups()
        if in_background:
            background.append(f"{kw} {body}")
        elif cur is not None:
            if kw == "Then":
                if cur.steps and not cur.steps[-1].expected:
                    cur.steps[-1].expected = body
                else:
                    cur.steps.append(ImportedStep(action="", expected=body))
                seen_then = True
            elif kw in {"And", "But", "*"}:
                if seen_then and cur.steps:
                    cur.steps[-1].expected = f"{cur.steps[-1].expected} and {body}".strip()
                else:
                    cur.steps.append(ImportedStep(action=f"{kw} {body}"))
            else:
                cur.steps.append(ImportedStep(action=f"{kw} {body}"))
                seen_then = False
    return tests


# ------------------------------------------------------------------ document
def render_test(t: ImportedTest) -> str:
    lines = [f"{t.id}: {t.title}"]
    if t.requirement_refs:
        lines.append("Covers: " + ", ".join(t.requirement_refs))
    for p in t.preconditions:
        lines.append(f"Precondition: {p}")
    for i, s in enumerate(t.steps, start=1):
        lines.append(f"{i}. {s.action}".rstrip() + (f" -> {s.expected}" if s.expected else ""))
    return "\n".join(lines)


def _to_document(
    raw: RawDocument, tests: list[ImportedTest], meta: dict[str, Any]
) -> ParsedDocument:
    aid = f"file:{raw.uri}"
    artifact = Artifact(
        id=aid,
        kind="testsuite",
        title=raw.uri.rsplit("/", 1)[-1],
        uri=raw.uri,
        version=raw.version,
        content_hash=content_hash(raw.data),
        fetched_at=raw.fetched_at,
        metadata={**raw.metadata, **meta},
    )
    text, sections, chunks = "", [], []
    for t in tests:
        body = render_test(t)
        start = len(text)
        text += body + "\n\n"
        sid = slugify(t.id) if re.search(r"[A-Za-z0-9]", t.id) else f"row-{t.source_row}"
        sec = Section(id=sid, path=["Tests", t.id], level=2, start=start, end=len(text), text=body)
        sections.append(sec)
        chunk = _make_chunk(artifact, sec, 1, body, (start, start + len(body)), "test")
        chunk.source_ref = chunk.source_ref.model_copy(update={"element_id": t.id})
        chunks.append(chunk)
    return ParsedDocument(
        artifact=artifact,
        text=normalize_doc_text(text),
        sections=sections,
        chunks=chunks,
        tests=tests,
    )


def parse_testsuite(raw: RawDocument) -> ParsedDocument:
    if len(raw.data) > MAX_BYTES * 4:
        raise DocumentTooLargeError(f"{raw.uri}: too large")
    suffix = raw.uri.lower().rsplit(".", 1)[-1]
    warnings: list[str] = []
    if suffix == "xlsx":
        sheets = read_xlsx(raw.data, raw.uri)
        tests: list[ImportedTest] = []
        used: list[str] = []
        for name, rows in sheets.items():
            if rows and looks_like_testsuite(rows[0]):
                tests += imported_from_rows(rows)
                used.append(name)
        meta: dict[str, Any] = {"format": "xlsx", "sheets": used}
    elif suffix == "csv":
        rows = list(csv.reader(io.StringIO(raw.data.decode("utf-8-sig", errors="replace"))))
        tests = imported_from_rows(rows)
        meta = {"format": "csv"}
    elif suffix == "feature":
        tests = imported_from_gherkin(raw.data.decode("utf-8", errors="replace"))
        meta = {"format": "gherkin"}
    else:
        raise ValueError(f"unsupported suite format .{suffix}")
    doc = _to_document(raw, tests, meta)
    doc.warnings += warnings
    if not tests:
        doc.warnings.append("no_tests_found")
    return doc
