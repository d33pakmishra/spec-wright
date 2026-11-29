"""PlantUML sources are untrusted input (PLAN §0A.8).

``!include``, ``!includeurl``, ``!includesub``, ``!import`` and ``!theme`` with a remote source
can read local files or make network requests (SSRF) in the render container. We reject them
*before* anything is parsed or rendered, and render with ``PLANTUML_SECURITY_PROFILE=SANDBOX``.
"""

from __future__ import annotations

import re

SANDBOX_PROFILE = "SANDBOX"

# preprocessor directives that touch the filesystem or network (case-insensitive in PlantUML)
_FORBIDDEN = re.compile(
    r"^\s*!(include\w*|import|theme\b.*\bfrom\b|pragma\s+\w*\s*(?:file|url)\b)", re.IGNORECASE
)
_URLISH = re.compile(r"(?:https?|file|ftp)://", re.IGNORECASE)


class PumlSecurityError(ValueError):
    """The diagram source uses a forbidden directive."""


def assert_safe(source: str, *, name: str = "<puml>") -> None:
    for lineno, line in enumerate(source.splitlines(), start=1):
        if _FORBIDDEN.match(line):
            raise PumlSecurityError(f"{name}:{lineno}: forbidden directive: {line.strip()[:80]}")
        stripped = line.lstrip()
        if stripped.startswith("!") and _URLISH.search(line):
            raise PumlSecurityError(f"{name}:{lineno}: remote reference in directive")
