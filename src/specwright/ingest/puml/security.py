"""PlantUML sources are untrusted input (PLAN §0A.8).

``!include``, ``!includeurl``, ``!includesub``, ``!import`` and ``!theme ... from`` can read local
files or make network requests (SSRF) in the render container. Built-in functions can too
(``%load_json``, ``%getenv``, ``%file_exists``) and so can ``<img:path>``. We reject all of them
*before* anything is parsed or rendered, and render with ``PLANTUML_SECURITY_PROFILE=SANDBOX``
(defence in depth: the scan alone is not the security boundary).
"""

from __future__ import annotations

import re
import unicodedata

SANDBOX_PROFILE = "SANDBOX"

# preprocessor directives that touch the filesystem or network (case-insensitive in PlantUML)
_DIRECTIVE = re.compile(
    r"^\s*!(include\w*|import|theme\b.*\bfrom\b|pragma\s+\w*\s*(?:file|url)\b)", re.IGNORECASE
)
# built-ins and embedded images that read files/URLs, anywhere in a line
_BUILTIN = re.compile(
    r"%(load_json|getenv|file_exists|dirpath|filename|get_json_attribute)\b|<img[:\s]",
    re.IGNORECASE,
)
_URLISH = re.compile(r"(?:https?|file|ftp)://", re.IGNORECASE)


class PumlSecurityError(ValueError):
    """The diagram source uses a forbidden construct."""


def _canonical(line: str) -> str:
    """NFKC and drop invisible format characters (BOM, ZWSP, ...) so they cannot hide a directive."""
    line = unicodedata.normalize("NFKC", line)
    return "".join(c for c in line if unicodedata.category(c) != "Cf")


def assert_safe(source: str, *, name: str = "<puml>") -> None:
    for lineno, raw in enumerate(source.splitlines(), start=1):
        line = _canonical(raw)
        if _DIRECTIVE.match(line):
            raise PumlSecurityError(f"{name}:{lineno}: forbidden directive: {line.strip()[:80]}")
        if (m := _BUILTIN.search(line)) is not None:
            raise PumlSecurityError(f"{name}:{lineno}: forbidden built-in: {m.group(0)}")
        if line.lstrip().startswith("!") and _URLISH.search(line):
            raise PumlSecurityError(f"{name}:{lineno}: remote reference in directive")
