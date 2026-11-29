"""A tiny tolerant HTML tree (stdlib ``html.parser``) plus hidden-content detection.

Real-world and exported HTML is not well-formed XML, so we do not use an XML parser here (XML
inputs go through ``defusedxml`` in the storage-format parser). Nothing is executed or fetched."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

VOID = frozenset(
    {"br", "img", "hr", "input", "meta", "link", "col", "area", "base", "wbr", "source"}
)
SKIP = frozenset(
    {"script", "style", "noscript", "template", "head", "iframe", "object", "embed", "svg"}
)
_HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:px|pt|em|rem|%)?\s*(?:;|$)|"
    r"opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)|(?:^|;)\s*color\s*:\s*(?:#f{3}(?:f{3})?|white)\s*(?:;|$)|"
    r"text-indent\s*:\s*-\d{3,}|position\s*:\s*absolute[^;]*left\s*:\s*-\d{3,}|height\s*:\s*0(?:px)?\s*;[^\"]*overflow\s*:\s*hidden",
    re.IGNORECASE,
)
_HIDDEN_CLASS = re.compile(
    r"(?:^|\s)(?:hidden|hide|sr-only|visually-hidden|aui-hide)(?:\s|$)", re.IGNORECASE
)


@dataclass
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[Node | str] = field(default_factory=list)

    def get(self, name: str, default: str = "") -> str:
        return self.attrs.get(name, default)

    @property
    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    def iter(self) -> list[Node]:
        out: list[Node] = []
        for c in self.children:
            if isinstance(c, Node):
                out.append(c)
                out.extend(c.iter())
        return out

    def find(self, pred: object) -> Node | None:
        for n in self.iter():
            if pred(n):  # type: ignore[operator]
                return n
        return None

    def text(self) -> str:
        return "".join(c if isinstance(c, str) else c.text() for c in self.children)


def is_hidden(node: Node) -> bool:
    a = node.attrs
    return (
        "hidden" in a
        or a.get("aria-hidden", "").lower() == "true"
        or bool(_HIDDEN_STYLE.search(a.get("style", "")))
        or bool(_HIDDEN_CLASS.search(a.get("class", "")))
        or node.tag in {"noscript", "template"}
    )


class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]
        self.comments = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        n = Node(tag.lower(), {k.lower(): (v or "") for k, v in attrs})
        self.stack[-1].children.append(n)
        if n.tag not in VOID:
            self.stack.append(n)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.stack[-1].children.append(Node(tag.lower(), {k.lower(): (v or "") for k, v in attrs}))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return  # unmatched end tags are ignored

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)

    def handle_comment(self, data: str) -> None:
        self.comments += 1  # comments are dropped (injection vector), but counted


def parse_html_tree(html: str) -> tuple[Node, int]:
    """Returns ``(root, n_comments_dropped)``."""
    b = _Builder()
    b.feed(html)
    b.close()
    return b.root, b.comments
