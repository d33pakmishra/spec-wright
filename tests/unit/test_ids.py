import pytest
from hypothesis import given
from hypothesis import strategies as st

from specwright.core import ids


def test_derived_test_id_matches_plan_example() -> None:
    cond = ids.condition_id("coupons", 11)
    assert cond == "COND-coupons-011"
    assert ids.test_id(cond, "BVA", "max+1") == "TC-COND-coupons-011-BVA-max+1"


def test_test_id_round_trip() -> None:
    tid = ids.test_id("COND-returns-003", "decision_table", "R4")
    assert tid == "TC-COND-returns-003-DT-R4"
    assert ids.parse_test_id(tid) == ("COND-returns-003", "DT", "R4")


@pytest.mark.parametrize(
    "bad",
    ["COND-Coupons-011", "COND-coupons-1", "REQ-coupons-011", "coupons-011"],
)
def test_test_id_rejects_non_condition(bad: str) -> None:
    with pytest.raises(ValueError):
        ids.test_id(bad, "BVA", "min")


def test_test_id_rejects_unknown_technique_and_bad_row_key() -> None:
    with pytest.raises(ValueError):
        ids.test_id("COND-a-001", "magic", "x")
    with pytest.raises(ValueError):
        ids.test_id("COND-a-001", "BVA", "has space")


def test_requirement_id_and_feature_of() -> None:
    assert ids.requirement_id("Order Management", 4) == "REQ-order-management-004"
    assert ids.feature_of("REQ-order-management-004") == "order-management"
    assert ids.feature_of("TC-COND-coupons-011-BVA-max+1") == "coupons"
    with pytest.raises(ValueError):
        ids.feature_of("nope")


def test_sequence_numbers_start_at_one() -> None:
    with pytest.raises(ValueError):
        ids.requirement_id("x", 0)


@given(st.text(min_size=1, max_size=40))
def test_slugify_is_idempotent_when_defined(text: str) -> None:
    try:
        s = ids.slugify(text)
    except ValueError:
        return
    assert ids.slugify(s) == s


@given(
    st.from_regex(r"[a-z0-9]+(-[a-z0-9]+){0,2}", fullmatch=True),
    st.integers(min_value=1, max_value=9999),
    st.sampled_from(sorted(ids.TECHNIQUE_CODES)),
    st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_.+\-]{0,15}", fullmatch=True),
)
def test_derived_ids_are_deterministic_and_parseable(
    feature: str, n: int, technique: str, row: str
) -> None:
    cond = ids.condition_id(feature, n)
    tid = ids.test_id(cond, technique, row)
    assert tid == ids.test_id(cond, technique, row)
    assert ids.parse_test_id(tid) == (cond, ids.TECHNIQUE_CODES[technique], row)
