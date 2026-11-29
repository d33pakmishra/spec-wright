"""Corpus rules from AGENTS.md / ADR 0003, enforced instead of remembered."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "bench" / "corpus"
TEXT_SUFFIXES = {".md", ".yaml", ".yml", ".puml", ".json", ".txt"}
# fictional-only corpus: no real marketplaces, payment brands or retailers
DENYLIST = re.compile(
    r"\b(flipkart|amazon|paytm|phonepe|razorpay|visa|mastercard|myntra|walmart|ebay|swiggy|zomato|"
    r"bigbasket|meesho|nykaa|snapdeal|ajio|google\s*pay|apple\s*pay|shopify|alibaba|aliexpress)\b",
    re.IGNORECASE,
)


def corpus_text_files() -> list[Path]:
    return [p for p in CORPUS.rglob("*") if p.is_file() and p.suffix in TEXT_SUFFIXES]


def test_no_real_brand_names_in_the_corpus() -> None:
    files = corpus_text_files()
    assert files
    for p in files:
        # the README may state the prohibition itself; it must not name a brand either
        hit = DENYLIST.search(p.read_text(encoding="utf-8"))
        assert hit is None, f"{p.relative_to(ROOT)} mentions real brand {hit.group(0)!r}"


def test_every_v1_content_file_is_marked_draft_with_provenance() -> None:
    v1 = CORPUS / "v1" / "files"
    for p in [*v1.glob("md/*.md"), *v1.glob("openapi/*.yaml"), *v1.glob("puml/*.puml")]:
        head = "\n".join(p.read_text(encoding="utf-8").splitlines()[:12]).lower()
        assert "draft" in head, f"{p.relative_to(ROOT)} is not marked draft"
        assert "claude-opus" in head, f"{p.relative_to(ROOT)} has no drafted_by provenance"


def test_pipeline_ingest_path_excludes_the_review_aid_readme() -> None:
    """bench/corpus/v1/README.md holds a key-limits table for the owner: it must not be ingested."""
    cfg = (ROOT / "specwright.example.yaml").read_text(encoding="utf-8")
    assert "path: bench/corpus/v1/files" in cfg
    assert "path: bench/corpus/v1," not in cfg
    assert "path: bench/corpus/v1}" not in cfg
