"""Derived, never allocated, identifiers (PLAN §0A.4).

Requirement IDs are the only allocated ones (``REQ-<feature>-<nnn>``, assigned through the
persisted ledger in a later phase). Condition and test IDs are *derived*:

    COND-<feature>-<nnn>                     condition
    TC-<condition id>-<technique>-<row key>  e.g. TC-COND-coupons-011-BVA-max+1

so the same skeleton row always yields the same test ID, which makes maintenance a plain diff.
"""

from __future__ import annotations

import re
from typing import Final

TECHNIQUE_CODES: Final[dict[str, str]] = {
    "EP": "EP",
    "BVA": "BVA",
    "decision_table": "DT",
    "state_transition": "ST",
    "pairwise": "PW",
    "error_guessing": "EG",
    "use_case": "UC",
}

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_FEATURE = r"[a-z0-9]+(?:-[a-z0-9]+)*"
REQ_ID_RE: Final = re.compile(rf"^REQ-(?P<feature>{_FEATURE})-(?P<n>\d{{3,}})$")
COND_ID_RE: Final = re.compile(rf"^COND-(?P<feature>{_FEATURE})-(?P<n>\d{{3,}})$")
ROW_KEY_RE: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+\-]*$")
TEST_ID_RE: Final = re.compile(
    rf"^TC-(?P<cond>COND-{_FEATURE}-\d{{3,}})-(?P<tech>[A-Z]{{2,3}})-(?P<row>[A-Za-z0-9][A-Za-z0-9_.+\-]*)$"
)


def slugify(text: str) -> str:
    """Lowercase, hyphen-separated, ASCII-only slug. Raises if nothing usable remains."""
    slug = _SLUG_RE.sub("-", text.lower()).strip("-")
    if not slug:
        raise ValueError(f"cannot slugify {text!r}")
    return slug


def requirement_id(feature: str, n: int) -> str:
    _check_n(n)
    return f"REQ-{slugify(feature)}-{n:03d}"


def condition_id(feature: str, n: int) -> str:
    _check_n(n)
    return f"COND-{slugify(feature)}-{n:03d}"


def test_id(condition: str, technique: str, row_key: str) -> str:
    """Deterministic test ID from a condition ID, a technique name and the skeleton row key."""
    if not COND_ID_RE.match(condition):
        raise ValueError(f"not a condition id: {condition!r}")
    if technique not in TECHNIQUE_CODES:
        raise ValueError(f"unknown technique: {technique!r}")
    if not ROW_KEY_RE.match(row_key):
        raise ValueError(f"invalid row key: {row_key!r}")
    return f"TC-{condition}-{TECHNIQUE_CODES[technique]}-{row_key}"


# pytest would otherwise try to collect this helper because of its name.
test_id.__test__ = False  # type: ignore[attr-defined]


def parse_test_id(value: str) -> tuple[str, str, str]:
    """Inverse of :func:`test_id`: returns ``(condition_id, technique_code, row_key)``."""
    m = TEST_ID_RE.match(value)
    if not m:
        raise ValueError(f"not a derived test id: {value!r}")
    return m["cond"], m["tech"], m["row"]


def feature_of(identifier: str) -> str:
    """Feature slug of a REQ/COND/TC id."""
    if identifier.startswith("TC-"):
        identifier = parse_test_id(identifier)[0]
    for rx in (REQ_ID_RE, COND_ID_RE):
        m = rx.match(identifier)
        if m:
            return m["feature"]
    raise ValueError(f"not a Specwright id: {identifier!r}")


def _check_n(n: int) -> None:
    if n < 1:
        raise ValueError("sequence numbers start at 1")
