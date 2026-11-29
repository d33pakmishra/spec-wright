from hypothesis import given
from hypothesis import strategies as st

from specwright.core import fingerprint as fp


def test_cosmetic_edits_do_not_change_fingerprint() -> None:
    a = "COD is not allowed above ₹50,000."
    b = "  cod IS not allowed   above ₹50,000 "
    assert fp.text_fingerprint(a) == fp.text_fingerprint(b)


def test_semantic_change_changes_fingerprint() -> None:
    assert fp.text_fingerprint("limit is 50000") != fp.text_fingerprint("limit is 25000")


def test_content_hash_is_exact() -> None:
    assert fp.content_hash("a b") != fp.content_hash("a  b")
    assert fp.content_hash("x").startswith("sha256:")


def test_structured_fingerprint_ignores_key_order_and_string_cosmetics() -> None:
    a = {"qty": 1, "note": "Hello  World", "list": ["A", "b"]}
    b = {"list": ["a", "B"], "note": "hello world", "qty": 1}
    assert fp.structured_fingerprint(a) == fp.structured_fingerprint(b)
    assert fp.structured_fingerprint(a) != fp.structured_fingerprint({**a, "qty": 2})


@given(st.text())
def test_normalize_is_idempotent(text: str) -> None:
    once = fp.normalize_text(text)
    assert fp.normalize_text(once) == once


@given(st.text(), st.integers(min_value=1, max_value=4))
def test_extra_whitespace_never_matters(text: str, extra: int) -> None:
    padded = (" " * extra) + text.replace(" ", " " * (extra + 1)) + ("\n" * extra)
    assert fp.text_fingerprint(padded) == fp.text_fingerprint(text)
