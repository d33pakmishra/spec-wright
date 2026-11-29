"""Synthetic DOCX / XLSX / CSV / Gherkin writers and a seeded ``existing_tests`` generator.

Pure stdlib (zipfile). Everything is SYNTHETIC. ``make_existing_tests`` derives ~60 tests from the
v1 OpenAPI constraints and seeds duplicates, stale tests, vague expectations and coverage gaps *by
construction*, so the ground truth is exact (the audit eval in Phase 4 can use it; it is not gold)."""

from __future__ import annotations

import io
import random
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from specwright.ingest.types import ApiOperation, ImportedStep, ImportedTest

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), content)
    return buf.getvalue()


# ------------------------------------------------------------------ DOCX
def write_docx(blocks: Sequence[tuple[str, object]], title: str = "Synthetic spec") -> bytes:
    """``blocks``: ("h1"|"h2"|"p"|"li"|"hidden"|"table", payload). ``hidden`` is a w:vanish run;
    ``table`` payload is a list of rows."""
    body: list[str] = []
    for kind, payload in blocks:
        if kind in {"h1", "h2", "h3"}:
            body.append(
                f'<w:p><w:pPr><w:pStyle w:val="Heading{kind[1]}"/></w:pPr><w:r><w:t>{escape(str(payload))}</w:t></w:r></w:p>'
            )
        elif kind == "li":
            body.append(
                f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>{escape(str(payload))}</w:t></w:r></w:p>'
            )
        elif kind == "hidden":
            body.append(
                f"<w:p><w:r><w:t>Visible. </w:t></w:r><w:r><w:rPr><w:vanish/></w:rPr><w:t>{escape(str(payload))}</w:t></w:r></w:p>"
            )
        elif kind == "deleted":
            body.append(
                f'<w:p><w:r><w:t>Kept. </w:t></w:r><w:del w:id="1" w:author="x"><w:r><w:t>{escape(str(payload))}</w:t></w:r></w:del></w:p>'
            )
        elif kind == "table":
            rows = "".join(
                "<w:tr>"
                + "".join(f"<w:tc><w:p><w:r><w:t>{escape(c)}</w:t></w:r></w:p></w:tc>" for c in row)
                + "</w:tr>"
                for row in payload  # type: ignore[attr-defined]
            )
            body.append(f"<w:tbl>{rows}</w:tbl>")
        else:
            body.append(f"<w:p><w:r><w:t>{escape(str(payload))}</w:t></w:r></w:p>")
    document = f'<?xml version="1.0" encoding="UTF-8"?><w:document {_W}><w:body>{"".join(body)}</w:body></w:document>'
    styles = (
        f'<?xml version="1.0"?><w:styles {_W}>'
        + "".join(
            f'<w:style w:styleId="Heading{i}"><w:name w:val="heading {i}"/></w:style>'
            for i in (1, 2, 3)
        )
        + "</w:styles>"
    )
    core = (
        '<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{escape(title)}</dc:title></cp:coreProperties>'
    )
    return _zip(
        {
            "word/document.xml": document,
            "word/styles.xml": styles,
            "docProps/core.xml": core,
            "[Content_Types].xml": '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        }
    )


# ------------------------------------------------------------------ XLSX
def _col_name(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def write_xlsx(sheets: dict[str, list[list[str]]], *, shared_strings: bool = False) -> bytes:
    """Minimal workbook. ``shared_strings=True`` mimics Excel's real layout (t="s" cells)."""
    shared: list[str] = []
    sheet_xml: dict[str, str] = {}
    for si, (_name, rows) in enumerate(sheets.items(), start=1):
        out = []
        for r, row in enumerate(rows, start=1):
            cells = []
            for c, val in enumerate(row):
                if val == "":
                    continue
                ref = f"{_col_name(c)}{r}"
                if shared_strings:
                    if val not in shared:
                        shared.append(val)
                    cells.append(f'<c r="{ref}" t="s"><v>{shared.index(val)}</v></c>')
                else:
                    cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(val)}</t></is></c>')
            out.append(f'<row r="{r}">{"".join(cells)}</row>')
        sheet_xml[f"xl/worksheets/sheet{si}.xml"] = (
            '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetData>{''.join(out)}</sheetData></worksheet>"
        )
    wb = (
        '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
        + "".join(
            f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>'
            for i, n in enumerate(sheets, start=1)
        )
        + "</sheets></workbook>"
    )
    rels = (
        '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        + "</Relationships>"
    )
    files = {"xl/workbook.xml": wb, "xl/_rels/workbook.xml.rels": rels, **sheet_xml}
    if shared_strings:
        files["xl/sharedStrings.xml"] = (
            '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            + "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
            + "</sst>"
        )
    return _zip(files)


HEADER = [
    "Test ID",
    "Title",
    "Requirement IDs",
    "Technique",
    "Type",
    "Priority",
    "Preconditions",
    "Step #",
    "Action",
    "Expected Result",
    "Test Data",
    "Source",
    "Status",
    "Version",
]


def rows_from_tests(tests: list[ImportedTest]) -> list[list[str]]:
    rows = [HEADER]
    for t in tests:
        for i, s in enumerate(t.steps or [ImportedStep()], start=1):
            first = i == 1
            rows.append(
                [
                    t.id,
                    t.title if first else "",
                    ", ".join(t.requirement_refs) if first else "",
                    (t.technique or "") if first else "",
                    (t.type or "") if first else "",
                    (t.priority or "") if first else "",
                    "; ".join(t.preconditions) if first else "",
                    str(i),
                    s.action,
                    s.expected,
                    s.data or "",
                    "",
                    (t.status or "") if first else "",
                    "1" if first else "",
                ]
            )
    return rows


# ------------------------------------------------------------------ existing tests with seeded issues
@dataclass
class SeedManifest:
    """Ground truth by construction (synthetic, NOT gold)."""

    duplicates: list[tuple[str, str]] = field(default_factory=list)  # (original, copy)
    stale: list[str] = field(default_factory=list)
    vague: list[str] = field(default_factory=list)
    uncovered_operations: list[str] = field(default_factory=list)


def make_existing_tests(
    ops: list[ApiOperation], seed: int = 0, n_gaps: int = 4
) -> tuple[list[ImportedTest], SeedManifest]:
    rng = random.Random(seed)  # noqa: S311 - not security
    gaps = sorted(rng.sample([o.operation_id for o in ops], min(n_gaps, len(ops))))
    manifest = SeedManifest(uncovered_operations=gaps)
    tests: list[ImportedTest] = []

    def add(
        title: str,
        action: str,
        expected: str,
        op: ApiOperation,
        tech: str = "BVA",
        priority: str = "P2",
    ) -> ImportedTest:
        t = ImportedTest(
            id=f"T-{len(tests) + 1:03d}",
            title=title,
            technique=tech,
            priority=priority,
            type="negative",
            status="approved",
            preconditions=[f"Buyer is signed in; endpoint {op.method} {op.path}"],
            steps=[ImportedStep(action=action, expected=expected)],
            source_row=len(tests) + 2,
            extra={"operation": op.operation_id},
        )
        tests.append(t)
        return t

    covered_ops = [o for o in ops if o.operation_id not in gaps]
    for op in covered_ops:
        for p in op.params:
            if p.minimum is not None and p.maximum is not None and p.location == "body":
                lo, hi = int(p.minimum), int(p.maximum)
                add(
                    f"{op.operation_id}: {p.name} at upper limit {hi}",
                    f"Call {op.operation_id} with {p.name}={hi}",
                    f"Request accepted with the {p.name} unchanged",
                    op,
                    "BVA",
                    "P1",
                )
                add(
                    f"{op.operation_id}: {p.name} above upper limit {hi + 1}",
                    f"Call {op.operation_id} with {p.name}={hi + 1}",
                    f"Request rejected with an error code and status 422; {p.name} not stored",
                    op,
                    "BVA",
                    "P1",
                )
                add(
                    f"{op.operation_id}: {p.name} below lower limit {lo - 1}",
                    f"Call {op.operation_id} with {p.name}={lo - 1}",
                    "Request rejected with an error code and status 422",
                    op,
                    "BVA",
                )
            elif p.enum and p.location == "body":
                add(
                    f"{op.operation_id}: {p.name} rejects a value outside the enum",
                    f"Call {op.operation_id} with {p.name}=INVALID",
                    "Request rejected with status 400 VALIDATION_ERROR",
                    op,
                    "EP",
                )
            if p.pattern and p.location in {"body", "path", "query"}:
                add(
                    f"{op.operation_id}: {p.name} rejects a malformed value",
                    f"Call {op.operation_id} with {p.name}='!!bad!!'",
                    "Request rejected with status 400 VALIDATION_ERROR",
                    op,
                    "EP",
                )
            if p.max_length is not None and p.location in {"body", "query"}:
                add(
                    f"{op.operation_id}: {p.name} longer than {p.max_length} characters",
                    f"Call {op.operation_id} with a {p.name} of {p.max_length + 1} characters",
                    "Request rejected with status 400 VALIDATION_ERROR",
                    op,
                    "BVA",
                )
            if p.required and p.location == "body":
                add(
                    f"{op.operation_id}: {p.name} is required",
                    f"Call {op.operation_id} without {p.name}",
                    "Request rejected with status 400 VALIDATION_ERROR",
                    op,
                    "EP",
                )
        if len(tests) >= 41:
            break
    base = list(tests)

    # 8 duplicates / near-duplicates
    for orig in rng.sample(base, min(8, len(base))):  # originals come from covered ops only
        near = rng.random() < 0.5
        title = orig.title.replace("limit", "boundary") if near else orig.title
        copy = add(
            title,
            orig.steps[0].action.replace("Call", "Invoke") if near else orig.steps[0].action,
            orig.steps[0].expected,
            ApiOperation(operation_id=orig.extra["operation"], method="", path=""),
            orig.technique or "BVA",
        )
        manifest.duplicates.append((orig.id, copy.id))
    # 6 stale: behaviour that no longer exists in the v1 sources
    stale_specs = [
        (
            "Return to origin moves the order to RTO state",
            "Mark shipment refused",
            "Order state becomes RTO",
        ),
        (
            "Wallet-only payment supports split tender",
            "Pay with wallet and card in one attempt",
            "Both instruments are charged",
        ),
        ("Cart supports up to 100 lines", "Add the 51st distinct line", "Line accepted"),
        ("COD available above 1,00,000", "Place a COD order of 120000", "Order placed"),
        ("Coupons may be stacked without limit", "Apply a third coupon", "Third coupon applied"),
        ("Return window for electronics is 30 days", "Return a phone on day 25", "Return accepted"),
    ]
    for title, action, expected in stale_specs:
        t = add(title, action, expected, covered_ops[0], "EP")
        manifest.stale.append(t.id)
    # 5 vague expectations
    for _ in range(5):
        op = rng.choice(covered_ops)
        t = add(
            f"{op.operation_id}: general behaviour",
            f"Exercise {op.operation_id} normally",
            rng.choice(
                [
                    "Works properly",
                    "Behaves correctly",
                    "No issues",
                    "Is fine",
                    "Appropriate message shown",
                ]
            ),
            op,
            "EP",
        )
        manifest.vague.append(t.id)
    return tests, manifest


def to_gherkin(tests: list[ImportedTest]) -> str:
    out = ["Feature: Existing API tests (synthetic)", ""]
    for t in tests:
        tags = " ".join(
            f"@{x}" for x in [*t.requirement_refs, t.priority or "", t.technique or ""] if x
        )
        out += [f"  {tags}".rstrip(), f"  Scenario: {t.title}"]
        for s in t.steps:
            if s.action:
                out.append(
                    f"    When {s.action}"
                    if not s.action.startswith(("Given", "When"))
                    else f"    {s.action}"
                )
            if s.expected:
                out.append(f"    Then {s.expected}")
        out.append("")
    return "\n".join(out)
