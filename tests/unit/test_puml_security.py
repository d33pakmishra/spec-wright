from __future__ import annotations

import pytest

from specwright.ingest.puml.security import PumlSecurityError, assert_safe
from specwright.ingest.puml.stub_parser import parse_state_diagram


@pytest.mark.parametrize(
    "directive",
    [
        "!include /etc/passwd",
        "!INCLUDE foo.puml",
        "  !includeurl http://169.254.169.254/",
        "!includesub other.puml!X",
        "!import lib.zip",
        "!theme plain from https://example.com/themes",
    ],
)
def test_forbidden_directives_are_rejected(directive: str) -> None:
    with pytest.raises(PumlSecurityError):
        assert_safe(f"@startuml\n{directive}\n@enduml")


def test_ordinary_diagrams_and_comments_pass() -> None:
    assert_safe("@startuml\n' !include in a comment is fine\n[*] --> A\n@enduml")
    assert_safe("@startuml\nA --> B : see https://example.com in a label\n@enduml")


def test_error_reports_line_number() -> None:
    with pytest.raises(PumlSecurityError, match=r"x\.puml:3"):
        assert_safe("@startuml\n[*] --> A\n!include nope\n", name="x.puml")


def test_stub_parser_extracts_states_and_labelled_edges() -> None:
    g = parse_state_diagram('state "Long name" as L\n[*] --> L\nL --> M : go\n')
    assert {n.id: n.label for n in g.nodes} == {"L": "Long name", "[*]": "[*]", "M": "M"}
    assert [(e.source, e.target, e.label) for e in g.edges] == [
        ("[*]", "L", None),
        ("L", "M", "go"),
    ]
    assert g.confidence < 1.0  # stub parser never claims full confidence


def test_stub_parser_refuses_includes() -> None:
    with pytest.raises(PumlSecurityError):
        parse_state_diagram("!include /etc/passwd\n[*] --> A\n")


@pytest.mark.parametrize(
    "line",
    [
        'title %load_json("/etc/passwd")',
        "A --> B : %getenv('HOME')",
        "!$x = %file_exists('/etc/passwd')",
        "sprite $s <img:/etc/passwd>",
        "<img:https://example.com/x.png>",
        "\ufeff!include /etc/passwd",  # BOM in front of a directive
        "!\u200binclude /etc/passwd",  # zero-width space inside it
        "\u00a0\u00a0!include /etc/passwd",  # NBSP indentation
        "!INCLUDE_MANY a.puml",
        "!includedef x",
    ],
)
def test_file_reading_builtins_and_hidden_directives_are_rejected(line: str) -> None:
    with pytest.raises(PumlSecurityError):
        assert_safe(f"@startuml\n{line}\n@enduml")
