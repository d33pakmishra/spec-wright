from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from bench.tools.synth.docs import (
    SeedManifest,
    make_existing_tests,
    rows_from_tests,
    to_gherkin,
    write_docx,
    write_xlsx,
)

from specwright.config import ProjectConfig, SourceConfig
from specwright.core.models import RunRequest
from specwright.ingest.parsers.docx import parse_docx
from specwright.ingest.parsers.openapi import parse_openapi
from specwright.ingest.parsers.registry import Unsupported, parse_document
from specwright.ingest.parsers.testsuite import (
    imported_from_gherkin,
    imported_from_rows,
    looks_like_testsuite,
    map_columns,
    parse_testsuite,
)
from specwright.ingest.parsers.xlsx import read_xlsx
from specwright.ingest.types import ApiOperation, RawDocument
from specwright.ingest.ziputil import UnsafeArchiveError, open_safe_zip, read_entry
from specwright.knowledge.store import Store
from specwright.services.run_service import RunService

ROOT = Path(__file__).resolve().parents[2]


def raw(uri: str, data: bytes) -> RawDocument:
    return RawDocument(uri=uri, data=data, mime="x", version="v")


def ops() -> list[ApiOperation]:
    p = ROOT / "bench/corpus/v1/files/openapi/shopnova.openapi.yaml"
    return parse_openapi(raw(p.name, p.read_bytes())).api_ops


# ------------------------------------------------------------------ zip hardening
def make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in entries.items():
            z.writestr(k, v)
    return buf.getvalue()


def test_zip_bomb_is_refused_by_ratio() -> None:
    bomb = make_zip({"word/document.xml": b"0" * (60 * 1024 * 1024)})  # inflates ~1000x
    with pytest.raises(UnsafeArchiveError, match=r"compression ratio|inflate|expands|bytes"):
        open_safe_zip(bomb)


def test_path_traversal_and_absolute_entries_are_refused() -> None:
    for name in ("../evil.xml", "/etc/passwd", "a/../../b"):
        with pytest.raises(UnsafeArchiveError, match="unsafe entry path"):
            open_safe_zip(make_zip({name: b"x"}))


def test_entry_count_limit_and_not_a_zip() -> None:
    many = make_zip({f"f{i}.txt": b"x" for i in range(1001)})
    with pytest.raises(UnsafeArchiveError, match="entries exceeds"):
        open_safe_zip(many)
    with pytest.raises(UnsafeArchiveError, match="not a valid zip"):
        open_safe_zip(b"PK not really")


def test_read_entry_enforces_the_limit_even_if_the_header_lies() -> None:
    import random

    zf = open_safe_zip(make_zip({"a.txt": random.Random(1).randbytes(5000)}))  # incompressible
    assert len(read_entry(zf, "a.txt", limit=5000)) == 5000
    with pytest.raises(UnsafeArchiveError, match="exceeds"):
        read_entry(zf, "a.txt", limit=100)


# ------------------------------------------------------------------ xlsx
def test_xlsx_inline_and_shared_strings_both_read_correctly() -> None:
    sheets = {"Cases": [["A", "B", "C"], ["1", "", "3"], ["x", "y"]], "Other": [["only"]]}
    for shared in (False, True):
        got = read_xlsx(write_xlsx(sheets, shared_strings=shared))
        assert got["Cases"] == [["A", "B", "C"], ["1", "", "3"], ["x", "y"]]
        assert got["Other"] == [["only"]]


def test_xlsx_rejects_xxe_and_non_xlsx() -> None:
    evil = write_xlsx({"S": [["a"]]})
    zin = zipfile.ZipFile(io.BytesIO(evil))
    files = {n: zin.read(n) for n in zin.namelist()}
    files["xl/workbook.xml"] = (
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><workbook>&e;</workbook>'
    )
    with pytest.raises(Exception, match=r"(?i)entit|dtd|forbidden"):
        read_xlsx(make_zip(files))
    with pytest.raises(KeyError):
        read_xlsx(make_zip({"hello.txt": b"x"}))


# ------------------------------------------------------------------ docx
def test_docx_headings_lists_tables_and_core_title() -> None:
    blocks = [
        ("h1", "Returns spec"),
        ("p", "Intro text."),
        ("h2", "Windows"),
        ("li", "Electronics 10 days"),
        ("table", [["Category", "Days"], ["Fashion", "30"]]),
    ]
    d = parse_docx(raw("spec.docx", write_docx(blocks, title="Returns")))
    assert d.artifact.kind == "docx"
    assert d.artifact.title == "Returns"
    assert "# Returns spec" in d.text
    assert "## Windows" in d.text
    assert "- Electronics 10 days" in d.text
    assert "| Fashion | 30 |" in d.text
    assert [s.id for s in d.sections] == ["returns-spec", "returns-spec/windows"]


def test_docx_hidden_text_and_tracked_deletions_are_stripped_and_reported() -> None:
    blocks = [
        ("h1", "T"),
        ("hidden", "SECRET-VANISH"),
        ("deleted", "SECRET-DELETED"),
        ("p", "Normal."),
    ]
    d = parse_docx(raw("a.docx", write_docx(blocks)))
    blob = d.text + "".join(c.text for c in d.chunks)
    assert "SECRET" not in blob
    assert "Visible." in blob
    assert "Kept." in blob
    assert any(w.startswith("hidden_html_stripped:") for w in d.warnings)


def test_docx_without_document_xml_is_rejected() -> None:
    with pytest.raises(ValueError, match="not a Word document"):
        parse_docx(raw("a.docx", make_zip({"x.txt": b"1"})))


def test_docx_zip_bomb_is_refused() -> None:
    bomb = make_zip({"word/document.xml": b"<a>" + b"0" * (60 * 1024 * 1024) + b"</a>"})
    with pytest.raises(UnsafeArchiveError):
        parse_docx(raw("a.docx", bomb))


# ------------------------------------------------------------------ test suites
def test_column_mapping_aliases_and_explicit_mapping() -> None:
    cols = map_columns(["Test ID", "Name", "Expected Result", "Steps"])
    assert cols == {"id": 0, "title": 1, "expected": 2, "action": 3}
    assert map_columns(["Foo", "Bar"], {"title": "Bar"}) == {"title": 1}
    assert (
        looks_like_testsuite(["TC", "Title", "Action", "Expected"]) is True
    )  # via the action column
    assert looks_like_testsuite(["Test ID", "Title", "Action"]) is True
    assert looks_like_testsuite(["Date", "Amount"]) is False


def test_rows_group_steps_by_test_id() -> None:
    rows = [
        ["Test ID", "Title", "Step #", "Action", "Expected Result", "Priority"],
        ["T1", "First", "1", "do a", "see a", "P1"],
        ["T1", "", "2", "do b", "see b", ""],
        ["", "", "", "", "", ""],
        ["T2", "Second", "1", "x", "y", "P2"],
    ]
    tests = imported_from_rows(rows)
    assert [t.id for t in tests] == ["T1", "T2"]
    assert [(s.action, s.expected) for s in tests[0].steps] == [
        ("do a", "see a"),
        ("do b", "see b"),
    ]
    assert tests[0].priority == "P1"
    assert tests[0].source_row == 2


def test_gherkin_scenarios_tags_background_and_then_and() -> None:
    feature = """Feature: Cart
  Background:
    Given a signed-in buyer

  @REQ-cart-001 @P1 @BVA
  Scenario: Reject 11 units
    Given an empty cart
    When the buyer adds 11 units
    Then the request is rejected
    And the cart is unchanged

  Scenario: Accept 10 units
    When the buyer adds 10 units
    Then the request is accepted
"""
    a, b = imported_from_gherkin(feature)
    assert (a.title, a.priority, a.technique, a.requirement_refs) == (
        "Reject 11 units",
        "P1",
        "BVA",
        ["REQ-cart-001"],
    )
    assert a.preconditions == ["Given a signed-in buyer"]
    assert [(s.action, s.expected) for s in a.steps] == [
        ("Given an empty cart", ""),
        ("When the buyer adds 11 units", "the request is rejected and the cart is unchanged"),
    ]
    assert b.steps[0].expected == "the request is accepted"
    assert b.requirement_refs == []


def test_seeded_suite_round_trips_through_xlsx_csv_and_gherkin() -> None:
    tests, manifest = make_existing_tests(ops(), seed=0)
    assert 55 <= len(tests) <= 85
    xlsx = parse_testsuite(
        raw("existing.xlsx", write_xlsx({"Cases": rows_from_tests(tests)}, shared_strings=True))
    )
    assert [t.id for t in xlsx.tests] == [t.id for t in tests]
    assert [t.title for t in xlsx.tests] == [t.title for t in tests]
    first = xlsx.tests[0]
    assert (first.steps[0].action, first.steps[0].expected) == (
        tests[0].steps[0].action,
        tests[0].steps[0].expected,
    )
    assert xlsx.chunks[0].modality == "test"
    assert xlsx.chunks[0].source_ref.element_id == tests[0].id
    import csv

    buf = io.StringIO()
    csv.writer(buf).writerows(rows_from_tests(tests))
    assert [t.id for t in parse_document(raw("existing.csv", buf.getvalue().encode())).tests] == [
        t.id for t in tests
    ]
    gh = parse_document(raw("existing.feature", to_gherkin(tests).encode()))
    assert [t.title for t in gh.tests] == [t.title for t in tests]
    assert isinstance(manifest, SeedManifest)


def test_seeded_issues_match_their_construction() -> None:
    o = ops()
    tests, m = make_existing_tests(o, seed=0)
    ids = {t.id for t in tests}
    assert len(m.duplicates) == 8
    assert len(m.stale) == 6
    assert len(m.vague) == 5
    assert len(m.uncovered_operations) == 4
    assert all(a in ids and b in ids for a, b in m.duplicates)
    by_id = {t.id: t for t in tests}
    for orig, copy in m.duplicates:  # a duplicate really repeats the original's expectation
        assert by_id[orig].steps[0].expected == by_id[copy].steps[0].expected
    covered = {t.extra["operation"] for t in tests}
    assert not covered & set(m.uncovered_operations)  # gaps really have no tests
    assert all(
        by_id[i].steps[0].expected
        in {
            "Works properly",
            "Behaves correctly",
            "No issues",
            "Is fine",
            "Appropriate message shown",
        }
        for i in m.vague
    )
    assert make_existing_tests(o, seed=0)[1] == m  # deterministic
    assert make_existing_tests(o, seed=1)[1] != m


def test_registry_skips_csv_without_test_columns_and_unknown_suite_loudly() -> None:
    with pytest.raises(Unsupported, match="CSV without test-suite columns"):
        parse_document(raw("data.csv", b"date,amount\n2026-01-01,5\n"))


def test_store_keeps_imported_tests_and_run_service_ingests_a_mixed_folder(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    tests, _ = make_existing_tests(ops(), seed=0)
    (docs / "existing.xlsx").write_bytes(write_xlsx({"Cases": rows_from_tests(tests)}))
    (docs / "spec.docx").write_bytes(write_docx([("h1", "Spec"), ("p", "Body.")]))
    (docs / "suite.feature").write_text(to_gherkin(tests[:3]))
    cfg = ProjectConfig(project="p", sources=[SourceConfig(type="folder", path="docs")])
    store = Store()
    r = RunService(cfg, store, base_dir=tmp_path).start(RunRequest(workflow="ingest"))
    assert r.counts == {"added": 3}
    assert len(store.imported_tests("file:existing.xlsx")) == len(tests)
    assert len(store.imported_tests("file:suite.feature")) == 3
    assert store.get_artifact("file:spec.docx") is not None
    store.upsert(
        parse_document(raw("existing.xlsx", write_xlsx({"Cases": rows_from_tests(tests[:5])}))),
        "r2",
    )
    assert len(store.imported_tests("file:existing.xlsx")) == 5  # replaced, not accumulated
