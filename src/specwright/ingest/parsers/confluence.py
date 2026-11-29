"""Confluence pages (HTML export and storage-format XML) -> normalised Markdown -> sections/chunks.

Pages are converted to Markdown (headings, tables, lists, code, macros) and then go through the
same section/chunk machinery as ``.md`` files, so spans and quotes behave identically. Hidden
content (display:none, comments, white-on-white, aria-hidden ...) is dropped *during conversion*
and reported (PLAN §0A.8).

NOTE: the HTML shape is modelled on Confluence's space export but has only been exercised with
synthetic pages (bench/tools/synth/confluence.py). Validate against a real export when available."""

from __future__ import annotations

import re
from typing import Any
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SafeET

from specwright.core.fingerprint import content_hash
from specwright.ingest.parsers.htmltree import SKIP, Node, is_hidden, parse_html_tree
from specwright.ingest.parsers.markdown import MAX_BYTES, DocumentTooLargeError, parse_markdown
from specwright.ingest.types import ParsedDocument, RawDocument, normalize_doc_text


class UnsafeXmlError(ValueError):
    """The XML input uses a DTD or entity declaration."""


_WS = re.compile(r"[ \t\r\f\v]+")
_STORAGE_NS = (
    'xmlns:ac="http://atlassian.com/content" xmlns:ri="http://atlassian.com/resource/identifier" '
    'xmlns:atlassian="http://atlassian.com/atlassian"'
)
PANELS = {"info": "Info", "note": "Note", "warning": "Warning", "tip": "Tip"}
# exact class tokens: substring matching confuses "information" with "info"
PANEL_CLASSES = {
    "warning": "Warning",
    "note": "Note",
    "tip": "Tip",
    "info": "Info",
    "information": "Info",
}
_DTD = re.compile(r"<!\s*(?:DOCTYPE|ENTITY|ELEMENT|ATTLIST)", re.IGNORECASE)


class _Ctx:
    def __init__(self) -> None:
        self.hidden = 0
        self.attachments: list[str] = []
        self.macros: set[str] = set()


def _cell(text: str) -> str:
    return _WS.sub(" ", text.replace("\n", " ").replace("|", "\\|")).strip()


def _inline(n: Node | str, ctx: _Ctx) -> str:
    if isinstance(n, str):
        return _WS.sub(" ", n.replace("\xa0", " "))
    if is_hidden(n) or n.tag in SKIP:
        ctx.hidden += is_hidden(n)
        return ""
    t = n.tag
    inner = "".join(_inline(c, ctx) for c in n.children)
    if t in {"strong", "b"} and inner.strip():
        return f"**{inner.strip()}**"
    if t in {"em", "i"} and inner.strip():
        return f"*{inner.strip()}*"
    if t == "code" and inner.strip():
        return f"`{inner.strip()}`"
    if t == "br":
        return " "
    if t == "img":
        src = n.get("src") or n.get("data-image-src")
        if src:
            ctx.attachments.append(src)
        return f"[image: {n.get('alt') or src.rsplit('/', 1)[-1]}]" if src else ""
    if t == "span" and ("status-macro" in n.classes or "aui-lozenge" in n.classes):
        ctx.macros.add("status")
        return f"[STATUS: {inner.strip()}]"
    return inner


def _table(n: Node, ctx: _Ctx) -> str:
    rows: list[list[str]] = []
    header_rows = 0
    for tr in [x for x in n.iter() if x.tag == "tr"]:
        if is_hidden(tr):
            ctx.hidden += 1
            continue
        cells = [
            c
            for c in tr.children
            if isinstance(c, Node) and c.tag in {"th", "td"} and not is_hidden(c)
        ]
        if not cells:
            continue
        if all(c.tag == "th" for c in cells) and not rows:
            header_rows = 1
        rows.append([_cell("".join(_inline(x, ctx) for x in c.children)) for c in cells])
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    head, body = (rows[0], rows[1:]) if header_rows or len(rows) > 1 else (rows[0], [])
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(lines)


def _blocks(n: Node | str, ctx: _Ctx, depth: int = 0) -> list[str]:
    if isinstance(n, str):
        t = _WS.sub(" ", n).strip()
        return [t] if t else []
    if is_hidden(n) or n.tag in SKIP:
        ctx.hidden += is_hidden(n)
        return []
    t = n.tag
    if t in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        text = _WS.sub(" ", "".join(_inline(c, ctx) for c in n.children)).strip()
        return [f"{'#' * int(t[1])} {text}"] if text else []
    if t == "table":
        md = _table(n, ctx)
        return [md] if md else []
    if t in {"ul", "ol"}:
        out: list[str] = []
        for i, li in enumerate(
            [c for c in n.children if isinstance(c, Node) and c.tag == "li"], start=1
        ):
            if is_hidden(li):
                ctx.hidden += 1
                continue
            head = "".join(
                _inline(c, ctx)
                for c in li.children
                if not (isinstance(c, Node) and c.tag in {"ul", "ol"})
            )
            bullet = f"{i}." if t == "ol" else "-"
            out.append(f"{'  ' * depth}{bullet} {_WS.sub(' ', head).strip()}")
            for sub in li.children:
                if isinstance(sub, Node) and sub.tag in {"ul", "ol"}:
                    out.extend("\n".join(_blocks(sub, ctx, depth + 1)).split("\n"))
        return ["\n".join(out)] if out else []
    if (
        t == "pre"
        or ("code" in n.classes and t == "div")
        or (t == "div" and "codeContent" in n.classes)
    ):
        code = n.text().strip("\n")
        return [f"```\n{code}\n```"] if code.strip() else []
    if t == "blockquote":
        inner = "\n\n".join(b for c in n.children for b in _blocks(c, ctx, depth))
        return ["\n".join("> " + ln for ln in inner.split("\n"))] if inner else []
    if t == "hr":
        return ["---"]
    if t == "p":
        text = _WS.sub(" ", "".join(_inline(c, ctx) for c in n.children)).strip()
        return [text] if text else []
    if t == "div" and (classes := n.classes) & {"confluence-information-macro", "aui-message"}:
        kind = next(
            (
                label
                for key, label in PANEL_CLASSES.items()
                if f"confluence-information-macro-{key}" in classes
            ),
            "Info",
        )
        ctx.macros.add(kind.lower())
        inner = "\n\n".join(b for c in n.children for b in _blocks(c, ctx, depth))
        return (
            [
                "\n".join(
                    f"> **{kind}:** " + ln if i == 0 else "> " + ln
                    for i, ln in enumerate(inner.split("\n"))
                )
            ]
            if inner
            else []
        )
    if t == "div" and "expand-container" in n.classes:
        ctx.macros.add("expand")
    # inline-ish container or generic wrapper: recurse
    if t in {"span", "a", "strong", "b", "em", "i", "code", "img", "br"}:
        text = _inline(n, ctx).strip()
        return [text] if text else []
    return [b for c in n.children for b in _blocks(c, ctx, depth)]


def html_to_markdown(root: Node, title: str) -> tuple[str, _Ctx]:
    ctx = _Ctx()
    main = (
        root.find(lambda n: n.get("id") == "main-content")
        or root.find(lambda n: "wiki-content" in n.classes)
        or root.find(lambda n: n.tag == "body")
        or root
    )
    blocks = [b for c in main.children for b in _blocks(c, ctx)]
    md = "\n\n".join(blocks)
    if title and not re.match(r"\s*#\s", md):
        md = f"# {title}\n\n{md}"
    return md, ctx


def _title(root: Node, fallback: str) -> str:
    h = root.find(lambda n: n.get("id") == "title-text" or n.get("id") == "title-heading")
    if h is not None and h.text().strip():
        return h.text().strip()
    t = root.find(lambda n: n.tag == "title")
    if t is not None and t.text().strip():
        raw = t.text().strip()
        return raw.split(" : ", 1)[1].strip() if " : " in raw else raw
    return fallback


def _meta(root: Node) -> dict[str, str]:
    return {
        m.get("name"): m.get("content") for m in root.iter() if m.tag == "meta" and m.get("name")
    }


def _finish(
    raw: RawDocument,
    md: str,
    title: str,
    page_id: str,
    version: str,
    ctx: _Ctx,
    extra: dict[str, Any],
    comments: int,
) -> ParsedDocument:
    doc = parse_markdown(
        RawDocument(
            uri=raw.uri,
            data=md.encode("utf-8"),
            mime="text/markdown",
            version=version,
            metadata=raw.metadata,
            fetched_at=raw.fetched_at,
        ),
        artifact_id=f"confluence:{page_id}",
    )
    doc.artifact = doc.artifact.model_copy(
        update={
            "kind": "confluence",
            "title": title,
            "content_hash": content_hash(raw.data),
            "version": version,
            "metadata": {
                **doc.artifact.metadata,
                **extra,
                "attachments": sorted(set(ctx.attachments)),
                "macros": sorted(ctx.macros),
                "confluence_page_id": page_id,
            },
        }
    )
    hidden = ctx.hidden + comments
    if hidden:
        doc.warnings.append(f"hidden_html_stripped:{hidden}")
    return doc


def parse_confluence_html(raw: RawDocument) -> ParsedDocument:
    if len(raw.data) > MAX_BYTES:
        raise DocumentTooLargeError(f"{raw.uri}: too large")
    html = normalize_doc_text(raw.data.decode("utf-8", errors="replace"))
    root, comments = parse_html_tree(html)
    meta = _meta(root)
    stem = raw.uri.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    title = _title(root, stem)
    md, ctx = html_to_markdown(root, title)
    page_id = meta.get("ajs-page-id") or raw.metadata.get("page_id") or stem
    version = meta.get("ajs-page-version") or raw.version
    labels = [x.strip() for x in meta.get("confluence-labels", "").split(",") if x.strip()]
    return _finish(
        raw,
        md,
        title,
        str(page_id),
        str(version),
        ctx,
        {"labels": labels, "space": meta.get("ajs-space-key", "")},
        comments,
    )


# ------------------------------------------------------------------ storage format (XML)
def _to_node(el: Element, ctx: _Ctx) -> Node:
    tag = el.tag
    if "}" in tag:  # {ns}local -> prefix:local for the two Atlassian namespaces
        ns, local = tag[1:].split("}")
        tag = (
            "ac:" if ns.endswith("/content") else "ri:" if ns.endswith("/identifier") else ""
        ) + local
    node = Node(
        tag.lower(), {(k.split("}")[-1] if "}" in k else k): v for k, v in el.attrib.items()}
    )
    if el.text:
        node.children.append(el.text)
    for ch in el:
        node.children.append(_to_node(ch, ctx))
        if ch.tail:
            node.children.append(ch.tail)
    return node


def _storage_to_html(node: Node, ctx: _Ctx) -> Node:
    """Rewrite Atlassian storage macros into the HTML shapes the converter understands."""
    out = Node(node.tag, dict(node.attrs))
    for c in node.children:
        out.children.append(c if isinstance(c, str) else _storage_to_html(c, ctx))
    if node.tag == "ac:structured-macro":
        name = node.get("name") or node.get("ac:name")
        params = {
            p.get("name") or p.get("ac:name"): p.text().strip()
            for p in node.iter()
            if p.tag == "ac:parameter"
        }
        # children were converted bottom-up, so locate the body in the ORIGINAL node list and take
        # its (index-aligned) converted counterpart: matching on out.children would miss it
        body_idx = next(
            (
                i
                for i, c in enumerate(node.children)
                if isinstance(c, Node) and c.tag in {"ac:rich-text-body", "ac:plain-text-body"}
            ),
            None,
        )
        body = out.children[body_idx] if body_idx is not None else None
        if not isinstance(body, Node):
            body = None
        if name == "status":
            ctx.macros.add("status")
            return Node("span", {"class": "status-macro aui-lozenge"}, [params.get("title", "")])
        if name in PANELS:
            return Node(
                "div",
                {"class": f"confluence-information-macro confluence-information-macro-{name}"},
                list(body.children) if body else [],
            )
        if name == "code":
            return Node("pre", {}, [body.text() if body else ""])
        if name == "expand":
            ctx.macros.add("expand")
            return Node("div", {"class": "expand-container"}, list(body.children) if body else [])
        return Node("div", {}, list(body.children) if body else [])
    if node.tag == "ac:image":
        att = next((c for c in node.iter() if c.tag == "ri:attachment"), None)
        if att is not None:
            return Node("img", {"src": att.get("filename"), "alt": att.get("filename")})
    if node.tag in {"ac:rich-text-body", "ac:plain-text-body"}:
        return Node("div", {}, out.children)
    return out


def parse_confluence_storage(
    raw: RawDocument, title: str, page_id: str, version: str
) -> ParsedDocument:
    """Parse a ``body.storage`` XHTML fragment (live API / XML export). XML is parsed with
    ``defusedxml``: DTDs, entities and external references are rejected (XXE hardening)."""
    if len(raw.data) > MAX_BYTES:
        raise DocumentTooLargeError(f"{raw.uri}: too large")
    body = raw.data.decode("utf-8", errors="replace")
    if _DTD.search(body):  # explicit, before any parser sees it (XXE / entity-expansion bombs)
        raise UnsafeXmlError(
            f"{raw.uri}: DTD/entity declarations are not allowed in storage format"
        )
    wrapped = f"<root {_STORAGE_NS}>{body}</root>"
    el = SafeET.fromstring(wrapped, forbid_dtd=True)  # raises on DOCTYPE / entity tricks
    ctx = _Ctx()
    tree = _storage_to_html(_to_node(el, ctx), ctx)
    md, ctx2 = html_to_markdown(Node("#root", {}, [tree]), title)
    ctx2.macros |= ctx.macros
    return _finish(raw, md, title, page_id, version, ctx2, {}, 0)
