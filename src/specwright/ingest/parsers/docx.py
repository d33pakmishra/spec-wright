"""DOCX parser (zipfile + defusedxml): headings, paragraphs, lists, tables, hyperlinks, images.

Hidden text (``w:vanish``) and tracked deletions (``w:del``) are dropped and reported: they are
injection vectors that a human reader never sees (PLAN §0A.8). The docling-based parser (extra
``docs``) can replace this for PDF and complex layouts later."""

from __future__ import annotations

import re
from typing import Any
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SafeET

from specwright.core.fingerprint import content_hash
from specwright.ingest.parsers.markdown import MAX_BYTES, DocumentTooLargeError, parse_markdown
from specwright.ingest.types import ParsedDocument, RawDocument
from specwright.ingest.ziputil import open_safe_zip, read_entry

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_HEADING = re.compile(r"^(?:Heading|heading)\s*(\d)$|^Title$")


def _q(tag: str, ns: str = W) -> str:
    return f"{{{ns}}}{tag}"


class _State:
    def __init__(self) -> None:
        self.hidden = 0
        self.images: list[str] = []


def _run_text(p: Element, st: _State) -> str:
    out: list[str] = []
    for r in p.iter(_q("r")):
        props = r.find(_q("rPr"))
        if props is not None and props.find(_q("vanish")) is not None:
            st.hidden += 1
            continue
        for child in r:
            if child.tag == _q("t"):
                out.append(child.text or "")
            elif child.tag in {_q("tab"), _q("br")}:
                out.append(" ")
        for blip in r.iter(_q("blip", A)):
            rid = blip.get(_q("embed", R))
            if rid:
                st.images.append(rid)
    return "".join(out)


def _para(p: Element, st: _State, styles: dict[str, str]) -> str:
    ppr = p.find(_q("pPr"))
    style = ""
    num = False
    if ppr is not None:
        ps = ppr.find(_q("pStyle"))
        style = (
            styles.get(ps.get(_q("val")) or "", ps.get(_q("val")) or "") if ps is not None else ""
        )
        num = ppr.find(_q("numPr")) is not None
    # tracked deletions are not part of the visible text
    if any(True for _ in p.iter(_q("del"))):
        for d in list(p.iter(_q("del"))):
            st.hidden += 1
            for r in list(d.iter(_q("r"))):
                for t in list(r.iter(_q("t"))):
                    t.text = ""
    text = re.sub(r"\s+", " ", _run_text(p, st)).strip()
    if not text:
        return ""
    m = _HEADING.match(style)
    if m:
        level = int(m.group(1)) if m.group(1) else 1
        return f"{'#' * min(level, 6)} {text}"
    if num or style.lower().startswith("list"):
        return f"- {text}"
    return text


def _table(tbl: Element, st: _State, styles: dict[str, str]) -> str:
    rows = []
    for tr in tbl.findall(_q("tr")):
        cells = []
        for tc in tr.findall(_q("tc")):
            cells.append(
                " ".join(_para(p, st, styles) for p in tc.findall(_q("p")))
                .replace("|", "\\|")
                .strip()
            )
        rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "|".join("---" for _ in rows[0]) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def docx_to_markdown(data: bytes, name: str = "<docx>") -> tuple[str, str, _State, dict[str, Any]]:
    zf = open_safe_zip(data, name=name)

    def parse(entry: str) -> Element:
        return SafeET.fromstring(read_entry(zf, entry), forbid_dtd=True)

    names = set(zf.namelist())
    if "word/document.xml" not in names:
        raise ValueError(f"{name}: not a Word document (no word/document.xml)")
    styles: dict[str, str] = {}
    if "word/styles.xml" in names:
        for s in parse("word/styles.xml").iter(_q("style")):
            nm = s.find(_q("name"))
            if nm is not None:
                styles[s.get(_q("styleId")) or ""] = nm.get(_q("val")) or ""
    rels: dict[str, str] = {}
    if "word/_rels/document.xml.rels" in names:
        rels = {
            r.get("Id") or "": r.get("Target") or "" for r in parse("word/_rels/document.xml.rels")
        }
    st = _State()
    body = parse("word/document.xml").find(_q("body"))
    blocks: list[str] = []
    for child in body if body is not None else []:
        if child.tag == _q("p"):
            t = _para(child, st, styles)
        elif child.tag == _q("tbl"):
            t = _table(child, st, styles)
        else:
            continue
        if t:
            blocks.append(t)
    core: dict[str, Any] = {}
    title = ""
    if "docProps/core.xml" in names:
        for el in parse("docProps/core.xml"):
            if el.tag.endswith("}title") and el.text:
                title = el.text.strip()
            core[el.tag.split("}")[-1]] = (el.text or "").strip()
    st.images = sorted({rels.get(r, r) for r in st.images})
    return "\n\n".join(blocks), title, st, core


def parse_docx(raw: RawDocument) -> ParsedDocument:
    if len(raw.data) > MAX_BYTES * 4:
        raise DocumentTooLargeError(f"{raw.uri}: too large")
    md, title, st, core = docx_to_markdown(raw.data, raw.uri)
    stem = raw.uri.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    doc = parse_markdown(
        RawDocument(
            uri=raw.uri,
            data=md.encode("utf-8"),
            mime="text/markdown",
            version=raw.version,
            metadata=raw.metadata,
            fetched_at=raw.fetched_at,
        ),
        artifact_id=f"file:{raw.uri}",
    )
    doc.artifact = doc.artifact.model_copy(
        update={
            "kind": "docx",
            "title": title or doc.artifact.title or stem,
            "content_hash": content_hash(raw.data),
            "metadata": {**doc.artifact.metadata, "core": core, "images": st.images},
        }
    )
    if st.hidden:
        doc.warnings.append(
            f"hidden_html_stripped:{st.hidden}"
        )  # same warning key as other hidden-text vectors
    return doc
