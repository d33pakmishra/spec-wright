"""PlantUML -> :class:`DiagramGraph` (state, activity, sequence). Replaces the Phase 0 stub.

Deterministic. Security first: sources go through :func:`assert_safe` (no includes / file reads).
Unsupported syntax is *reported* (``unsupported_syntax:<line>``) and lowers confidence; it is never
guessed at. ``[*]`` is one node ``[*]`` at top level and ``<composite>.[*]`` inside a composite.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from lark import Token, Tree
from lark.exceptions import LarkError

from specwright.core.models import DiagramEdge, DiagramGraph, DiagramNode
from specwright.ingest.puml.grammar import activity_parser, sequence_parser, state_parser
from specwright.ingest.puml.security import assert_safe

MAX_SOURCE_BYTES = 1024 * 1024
MAX_STATEMENT_CHARS = 2000

_START = re.compile(r"^\s*@startuml\b.*$", re.IGNORECASE)
_END = re.compile(r"^\s*@enduml\b", re.IGNORECASE)
_IGNORABLE = re.compile(
    r"^\s*(?:(?:title|header|footer|skinparam|hide|show|scale|autonumber|left to right direction|"
    r"top to bottom direction|!pragma|caption|mainframe|allow_?mixing|sprite|url|"
    r"set\s+namespaceSeparator)\b|== .* ==|\.\.\.|\|\|\||\|\|\d+\|\|)",
    re.IGNORECASE,
)
_BLOCK_OPEN = re.compile(
    r"^\s*(note|legend|title|header|footer|rnote|hnote)\b(?!.*:)(.*)$", re.IGNORECASE
)
_BLOCK_CLOSE = re.compile(
    r"^\s*(end\s*note|endnote|end\s*legend|endlegend|end\s*title|end\s*header|end\s*footer|end\s*rnote|end\s*hnote)\b",
    re.IGNORECASE,
)
_SKINPARAM_BLOCK = re.compile(r"^\s*(skinparam|style)\b.*\{\s*$", re.IGNORECASE)
_LABEL = re.compile(r"^(?P<event>[^\[/]*?)\s*(?:\[(?P<guard>[^\]]*)\])?\s*(?:/\s*(?P<action>.*))?$")
_STATE_DIAGRAM = re.compile(r"\[\*\]|^\s*state\b", re.MULTILINE)
_SEQUENCE = re.compile(
    r"^\s*(?:participant|actor|boundary|control|entity|database|collections|queue)\b", re.MULTILINE
)
_ACTIVITY = re.compile(
    r"^\s*(?:start\s*$|:.*;?\s*$|if\s*\(|while\s*\(|repeat\b|fork\b|partition\b)", re.MULTILINE
)


@dataclass
class _Builder:
    kind: str
    artifact_id: str
    nodes: dict[str, DiagramNode] = field(default_factory=dict)
    edges: list[DiagramEdge] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)

    def node(self, nid: str, label: str | None = None, kind: str | None = None) -> str:
        cur = self.nodes.get(nid)
        if cur is None:
            self.nodes[nid] = DiagramNode(id=nid, label=label or nid, kind=kind or self.kind)
        else:
            if label and cur.label == cur.id:
                self.nodes[nid] = cur.model_copy(update={"label": label})
        return nid

    def edge(
        self,
        src: str,
        dst: str,
        label: str | None = None,
        guard: str | None = None,
        action: str | None = None,
    ) -> None:
        self.edges.append(
            DiagramEdge(
                source=src,
                target=dst,
                label=label or None,
                guard=guard or None,
                action=action or None,
            )
        )

    def graph(self) -> DiagramGraph:
        n = len(self.unsupported)
        return DiagramGraph(
            artifact_id=self.artifact_id,
            diagram_type=self.kind,
            nodes=list(self.nodes.values()),
            edges=self.edges,
            extraction_method="puml_parser",
            confidence=max(0.3, 1.0 - 0.05 * n),
        )


def split_diagrams(source: str) -> list[list[str]]:
    """Statement lines of every ``@startuml..@enduml`` block (comments and blanks removed)."""
    blocks: list[list[str]] = []
    cur: list[str] | None = None
    skip_until: re.Pattern[str] | None = None
    in_block_comment = False
    for raw in source.splitlines():
        line = raw.strip()
        if in_block_comment:
            if "'/" in line:
                in_block_comment = False
            continue
        if line.startswith("/'"):
            in_block_comment = "'/" not in line
            continue
        if _START.match(line):
            cur = []
            continue
        if _END.match(line):
            if cur is not None:
                blocks.append(cur)
            cur = None
            continue
        if cur is None or not line or line.startswith("'"):
            continue
        if skip_until is not None:
            if skip_until.match(line):
                skip_until = None
            continue
        if _SKINPARAM_BLOCK.match(line):
            skip_until = re.compile(r"^\}")
            continue
        if (_BLOCK_OPEN.match(line) and not _IGNORABLE.match(line)) or line.lower() in {
            "title",
            "legend",
            "header",
            "footer",
        }:
            skip_until = _BLOCK_CLOSE
            continue
        if _IGNORABLE.match(line) or re.match(r"^\s*note\b", line, re.IGNORECASE):
            continue
        cur.append(line)
    return blocks


def detect_type(lines: list[str]) -> str:
    text = "\n".join(lines)
    if _SEQUENCE.search(text):
        return "sequence"
    if _ACTIVITY.search(text) and not re.search(r"\[\*\]|^\s*state\b", text, re.MULTILINE):
        return "activity"
    if _STATE_DIAGRAM.search(text):
        return "state"
    if re.search(r"^\s*\S+\s*<?[-.]+[a-z]*>{1,2}\s*\S+", text, re.MULTILINE):
        return "sequence"
    return "state"


def _unquote(s: str) -> str:
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] == '"' else s


def _tok(tree: Tree[Token], name: str) -> list[str]:
    return [str(t) for t in tree.scan_values(lambda v: isinstance(v, Token) and v.type == name)]


def split_label(raw: str | None) -> tuple[str | None, str | None, str | None]:
    """``event [guard] / action`` -> (event, guard, action)."""
    if not raw:
        return None, None, None
    m = _LABEL.match(raw.strip())
    if not m:
        return raw.strip(), None, None
    ev = (m["event"] or "").strip() or None
    return ev, (m["guard"] or "").strip() or None, (m["action"] or "").strip() or None


# --------------------------------------------------------------------------- state
def _parse_state(lines: list[str], artifact_id: str) -> DiagramGraph:
    b = _Builder("state", artifact_id)
    parser = state_parser()
    stack: list[str] = []

    def endpoint(tree: Tree[Token]) -> str:
        tok = next(t for t in tree.scan_values(lambda v: isinstance(v, Token)))
        ident = _unquote(str(tok))
        if tok.type == "STAR":
            ident = f"{stack[-1]}.[*]" if stack else "[*]"
        elif b.nodes.get(ident) is None:
            # a quoted display name that was declared with `as ID`
            for n in b.nodes.values():
                if n.label == ident and n.id != ident:
                    return n.id
        return b.node(ident, kind="initial_or_final" if tok.type == "STAR" else "state")

    for line in lines:
        if len(line) > MAX_STATEMENT_CHARS:
            b.unsupported.append(f"statement too long: {line[:40]}")
            continue
        try:
            tree = parser.parse(line)
        except LarkError:
            b.unsupported.append(line[:60])
            continue
        node = tree.children[0]
        assert isinstance(node, Tree)
        if node.data == "transition":
            eps = [c for c in node.children if isinstance(c, Tree)]
            arrow = _tok(node, "ARROW")[0]
            a, z = endpoint(eps[0]), endpoint(eps[1])
            if arrow.startswith("<") and not arrow.endswith(">"):
                a, z = z, a
            label = _tok(node, "LABEL")
            ev, guard, action = split_label(label[0] if label else None)
            b.edge(a, z, ev, guard, action)
        elif node.data in {"state_decl", "composite_open"}:
            quoted, ids = _tok(node, "QUOTED"), _tok(node, "ID")
            ident = ids[0] if ids else _unquote(quoted[0])
            b.node(ident, _unquote(quoted[0]) if quoted else None, "state")
            if node.data == "composite_open":
                b.nodes[ident] = b.nodes[ident].model_copy(update={"kind": "composite"})
                stack.append(ident)
        elif node.data == "composite_close":
            if stack:
                stack.pop()
            else:
                b.unsupported.append("unbalanced }")
        elif node.data == "state_desc":
            ep = endpoint(next(c for c in node.children if isinstance(c, Tree)))
            desc = _tok(node, "LABEL")
            cur = b.nodes[ep]
            attrs = dict(cur.attrs)
            attrs["description"] = (attrs.get("description", "") + " " + desc[0]).strip()
            b.nodes[ep] = cur.model_copy(update={"attrs": attrs})
    if stack:
        b.unsupported.append(f"unclosed composite state {stack[-1]}")
    return b.graph()


# --------------------------------------------------------------------------- sequence
def _parse_sequence(lines: list[str], artifact_id: str) -> DiagramGraph:
    b = _Builder("sequence", artifact_id)
    parser = sequence_parser()
    groups: list[str] = []
    for line in lines:
        try:
            tree = parser.parse(line)
        except LarkError:
            b.unsupported.append(line[:60])
            continue
        node = tree.children[0]
        assert isinstance(node, Tree)
        if node.data == "participant":
            kind = _tok(node, "KIND")[0]
            quoted, ids = _tok(node, "QUOTED"), _tok(node, "ID")
            if quoted and ids:
                b.node(ids[0], _unquote(quoted[0]), kind)
            else:
                ident = _unquote(quoted[0]) if quoted else ids[0]
                b.node(ident, ident, kind)
        elif node.data == "message":
            pids = [
                _unquote(str(next(iter(c.scan_values(lambda v: isinstance(v, Token))))))
                for c in node.children
                if isinstance(c, Tree)
            ]
            arrow = _tok(node, "ARROW")[0]
            a, z = pids[0], pids[1]
            if arrow.startswith("<"):
                a, z = z, a
            for ident in (a, z):
                if ident not in b.nodes:
                    for n in b.nodes.values():  # quoted use of a participant declared `as`
                        if n.label == ident:
                            ident = n.id
                            break
            a_id = (
                next((n.id for n in b.nodes.values() if n.label == a), a) if a not in b.nodes else a
            )
            z_id = (
                next((n.id for n in b.nodes.values() if n.label == z), z) if z not in b.nodes else z
            )
            b.node(a_id, kind="participant")
            b.node(z_id, kind="participant")
            label = _tok(node, "LABEL")
            b.edge(a_id, z_id, label[0].strip() if label else None, " / ".join(groups) or None)
        elif node.data == "group_open":
            g = _tok(node, "GROUP")[0]
            lab = _tok(node, "LABEL")
            groups.append(f"{g} {lab[0].strip()}".strip() if lab else g)
        elif node.data == "group_else":
            lab = _tok(node, "LABEL")
            if groups:
                head = groups[-1].split(" ", 1)[0]
                groups[-1] = f"{head} else {lab[0].strip()}".strip() if lab else f"{head} else"
        elif node.data == "group_end":
            if groups:
                groups.pop()
            else:
                b.unsupported.append("unbalanced end")
    return b.graph()


# --------------------------------------------------------------------------- activity
@dataclass
class _Frame:
    kind: str  # if | while | repeat | fork | switch
    decision: str = ""
    ends: list[tuple[str, str | None]] = field(default_factory=list)
    has_else: bool = False
    out_label: str | None = None
    first: str | None = None
    entry: list[tuple[str, str | None]] = field(default_factory=list)


def _parse_activity(lines: list[str], artifact_id: str) -> DiagramGraph:
    b = _Builder("activity", artifact_id)
    parser = activity_parser()
    counter = {"n": 0}
    open_ends: list[tuple[str, str | None]] = []
    stack: list[_Frame] = []
    pending_label: list[str | None] = [None]

    def new(kind: str, label: str) -> str:
        counter["n"] += 1
        return b.node(f"{kind}{counter['n']}", label, kind)

    def attach(nid: str) -> None:
        nonlocal open_ends
        for src, lab in open_ends:
            b.edge(src, nid, pending_label[0] or lab)
        pending_label[0] = None
        open_ends = [(nid, None)]
        for fr in stack:
            if fr.kind == "repeat" and fr.first is None:
                fr.first = nid

    # join multi-line actions: ":text" without a closing ";" continues on following lines
    joined: list[str] = []
    buf = ""
    for ln in lines:
        if buf:
            buf += " " + ln
            if ln.rstrip().endswith(";"):
                joined.append(buf)
                buf = ""
        elif ln.startswith(":") and not ln.rstrip().endswith(";"):
            buf = ln
        else:
            joined.append(ln)
    if buf:
        b.unsupported.append(f"unterminated action: {buf[:40]}")

    for line in joined:
        try:
            tree = parser.parse(line)
        except LarkError:
            b.unsupported.append(line[:60])
            continue
        node = tree.children[0]
        assert isinstance(node, Tree)
        conds = [
            str(t).strip()
            for t in node.scan_values(lambda v: isinstance(v, Token) and v.type == "COND")
        ]
        d = node.data
        if d == "action":
            attach(new("action", " ".join(_tok(node, "ACTION")[0][1:-1].split())))
        elif d == "arrow_label":
            pending_label[0] = _tok(node, "ARROWLABEL")[0][2:-1].strip() or None
        elif d == "terminal":
            word = (_tok(node, "TERM") or ["end"])[0]
            nid = new("start" if word == "start" else "end", word)
            attach(nid)
            if word != "start":
                open_ends = []
        elif d == "if_stmt":
            dec = new("decision", conds[0])
            attach(dec)
            stack.append(_Frame("if", decision=dec))
            open_ends = [(dec, conds[1] if len(conds) > 1 else None)]
        elif d == "elseif_stmt" and stack and stack[-1].kind == "if":
            fr = stack[-1]
            fr.ends += open_ends
            dec = new("decision", conds[0])
            for src, lab in [(fr.decision, fr.out_label)]:
                b.edge(src, dec, lab)
            fr.decision, fr.out_label = dec, None
            open_ends = [(dec, conds[1] if len(conds) > 1 else None)]
        elif d == "else_stmt" and stack and stack[-1].kind == "if":
            fr = stack[-1]
            fr.ends += open_ends
            fr.has_else = True
            open_ends = [(fr.decision, conds[0] if conds else fr.out_label)]
        elif d == "endif_stmt" and stack and stack[-1].kind == "if":
            fr = stack.pop()
            ends = fr.ends + open_ends
            if not fr.has_else:
                ends.append((fr.decision, fr.out_label))  # implicit empty else path
            open_ends = ends
        elif d == "while_stmt":
            dec = new("decision", conds[0])
            attach(dec)
            stack.append(_Frame("while", decision=dec))
            open_ends = [(dec, conds[1] if len(conds) > 1 else None)]
        elif d == "endwhile_stmt" and stack and stack[-1].kind == "while":
            fr = stack.pop()
            for src, lab in open_ends:
                b.edge(src, fr.decision, lab)
            open_ends = [(fr.decision, conds[0] if conds else None)]
        elif d == "repeat_stmt":
            stack.append(_Frame("repeat"))
        elif d == "repeatwhile_stmt" and stack and stack[-1].kind == "repeat":
            fr = stack.pop()
            dec = new("decision", conds[0])
            attach(dec)
            if fr.first is not None:
                b.edge(dec, fr.first, conds[1] if len(conds) > 1 else None)
            open_ends = [(dec, conds[2] if len(conds) > 2 else None)]
        elif d == "fork_stmt":
            f = new("fork", "fork")
            attach(f)
            stack.append(_Frame("fork", decision=f))
            open_ends = [(f, None)]
        elif d == "forkagain_stmt" and stack and stack[-1].kind == "fork":
            fr = stack[-1]
            fr.ends += open_ends
            open_ends = [(fr.decision, None)]
        elif d == "endfork_stmt" and stack and stack[-1].kind == "fork":
            fr = stack.pop()
            j = new("join", "join")
            open_ends = fr.ends + open_ends
            attach(j)
        elif d == "switch_stmt":
            dec = new("decision", conds[0])
            attach(dec)
            stack.append(_Frame("switch", decision=dec))
            open_ends = []  # until the first `case`
        elif d == "case_stmt" and stack and stack[-1].kind == "switch":
            fr = stack[-1]
            fr.ends += open_ends
            open_ends = [(fr.decision, conds[0])]
        elif d == "endswitch_stmt" and stack and stack[-1].kind == "switch":
            fr = stack.pop()
            open_ends = fr.ends + open_ends
        elif d in {"partition", "partition_close", "swimlane"}:
            continue
        else:
            b.unsupported.append(f"unbalanced or unsupported block: {line[:50]}")
    for fr in stack:
        b.unsupported.append(f"unclosed {fr.kind} block")
    return b.graph()


# --------------------------------------------------------------------------- public API
def parse_puml_source(source: str, artifact_id: str = "file:diagram.puml") -> list[DiagramGraph]:
    """Parse every ``@startuml`` block. Raises ``PumlSecurityError`` for forbidden constructs."""
    if len(source.encode("utf-8", errors="replace")) > MAX_SOURCE_BYTES:
        raise ValueError(f"{artifact_id}: PlantUML source exceeds {MAX_SOURCE_BYTES} bytes")
    assert_safe(source, name=artifact_id)
    out: list[DiagramGraph] = []
    for i, lines in enumerate(split_diagrams(source)):
        aid = artifact_id if i == 0 else f"{artifact_id}#{i + 1}"
        kind = detect_type(lines)
        build = {"state": _parse_state, "sequence": _parse_sequence, "activity": _parse_activity}[
            kind
        ]
        out.append(build(lines, aid))
    return out


def unsupported_syntax(graph: DiagramGraph) -> int:
    """Confidence encodes ``1 - 0.05 * n_unsupported`` (floor 0.3); this inverts it for reporting."""
    return round((1.0 - graph.confidence) / 0.05)


def parse_state_diagram(source: str, artifact_id: str = "file:stub.puml") -> DiagramGraph:
    """Compatibility wrapper for the Phase 0 stub's API (single state diagram)."""
    graphs = parse_puml_source(source, artifact_id)
    if not graphs:
        raise ValueError(f"{artifact_id}: no @startuml block")
    return graphs[0]
