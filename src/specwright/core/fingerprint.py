"""Content fingerprints for dedup and change detection. Normalisation is deliberately lossy
(case, whitespace, punctuation) so cosmetic edits do not change a fingerprint."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

_WS = re.compile(r"\s+")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_SENTENCE_DOT = re.compile(r"\.(?=\s|$)")
_BANG = re.compile(r"!(?!=)")  # "Done!" is cosmetic, "a != b" is not
# comparison operators change meaning ("qty < 10" vs "qty > 10"): never strip them
_PUNCT = re.compile(r"[^\w\s%+\-./₹$€£<>=≤≥≠]", re.UNICODE)


def _normalize_once(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).casefold()
    t = _THOUSANDS.sub("", t)  # 50,000 == 50000
    t = t.replace("!=", "≠")  # keep "not equal" distinct from "equal"
    t = _BANG.sub(" ", t)
    t = _PUNCT.sub(" ", t)
    t = _WS.sub(" ", t).strip()
    t = _SENTENCE_DOT.sub(" ", t)  # trailing full stops are cosmetic; 0.01 is kept
    return _WS.sub(" ", t).strip()


def normalize_text(text: str) -> str:
    """NFKC, casefold, drop most punctuation, collapse whitespace. Idempotent (runs to a
    fixed point, since removing one character class can expose another)."""
    prev, cur = text, _normalize_once(text)
    while cur != prev:
        prev, cur = cur, _normalize_once(cur)
    return cur


def sha1_of(payload: str) -> str:
    return "sha1:" + hashlib.sha1(payload.encode("utf-8"), usedforsecurity=False).hexdigest()


def content_hash(data: bytes | str) -> str:
    """Exact (not normalised) hash for artifacts/chunks: any byte change is a change."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def text_fingerprint(text: str) -> str:
    return sha1_of(normalize_text(text))


def canonical_json(value: Any) -> str:
    """Stable JSON: sorted keys, no whitespace, non-ASCII preserved."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _norm_data(value: Any) -> Any:
    if isinstance(value, str):
        return normalize_text(value)
    if isinstance(value, Mapping):
        return {str(k): _norm_data(v) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, bytes):
        return [_norm_data(v) for v in value]
    return value


def structured_fingerprint(value: Any) -> str:
    """Fingerprint of nested data with every string normalised."""
    return sha1_of(canonical_json(_norm_data(value)))
