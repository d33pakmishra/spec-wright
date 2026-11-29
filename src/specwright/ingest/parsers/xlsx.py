"""Minimal read-only XLSX reader (zipfile + defusedxml). No openpyxl dependency, hardened input."""

from __future__ import annotations

import re
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SafeET

from specwright.ingest.ziputil import open_safe_zip, read_entry

_NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
_CELL_REF = re.compile(r"^([A-Z]+)(\d+)$")
MAX_ROWS = 100_000
MAX_COLS = 200


def _col(ref: str) -> int:
    m = _CELL_REF.match(ref)
    if not m:
        raise ValueError(f"bad cell ref {ref!r}")
    n = 0
    for ch in m.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _text(el: Element) -> str:
    return "".join(t.text or "" for t in el.iter(f"{{{_NS['m']}}}t"))


def read_xlsx(data: bytes, name: str = "<xlsx>") -> dict[str, list[list[str]]]:
    """``{sheet name: rows}``; blank trailing cells are trimmed, rows keep their column positions."""
    zf = open_safe_zip(data, name=name)

    def parse(entry: str) -> Element:
        return SafeET.fromstring(read_entry(zf, entry), forbid_dtd=True)

    names = set(zf.namelist())
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        shared = [_text(si) for si in parse("xl/sharedStrings.xml").iter(f"{{{_NS['m']}}}si")]
    wb = parse("xl/workbook.xml")
    rels = {r.get("Id"): r.get("Target") for r in parse("xl/_rels/workbook.xml.rels")}
    out: dict[str, list[list[str]]] = {}
    for sheet in wb.iter(f"{{{_NS['m']}}}sheet"):
        target = rels.get(sheet.get(f"{{{_NS['r']}}}id") or "") or ""
        path = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
        if path not in names:
            continue
        rows: list[list[str]] = []
        for row in parse(path).iter(f"{{{_NS['m']}}}row"):
            if len(rows) >= MAX_ROWS:
                raise ValueError(f"{name}: sheet exceeds {MAX_ROWS} rows")
            cells: dict[int, str] = {}
            for c in row.findall("m:c", _NS):
                idx = _col(c.get("r", "A1"))
                if idx >= MAX_COLS:
                    continue
                t = c.get("t")
                v = c.find("m:v", _NS)
                if t == "s" and v is not None and v.text is not None:
                    cells[idx] = shared[int(v.text)]
                elif t == "inlineStr":
                    is_ = c.find("m:is", _NS)
                    cells[idx] = _text(is_) if is_ is not None else ""
                elif v is not None and v.text is not None:
                    cells[idx] = v.text
            width = (max(cells) + 1) if cells else 0
            rows.append([cells.get(i, "") for i in range(width)])
        out[sheet.get("name", path)] = rows
    return out
