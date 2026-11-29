"""PUML artifact parser: graphs for the technique tools plus a natural-language description chunk
for retrieval (PLAN §5.2, §7A.3). The raw source stays in ``artifact.metadata['source']``."""

from __future__ import annotations

from specwright.core.fingerprint import content_hash
from specwright.core.models import Artifact, DiagramGraph
from specwright.ingest.chunking import _make_chunk
from specwright.ingest.parsers.markdown import MAX_BYTES, DocumentTooLargeError
from specwright.ingest.puml.parser import parse_puml_source, unsupported_syntax
from specwright.ingest.types import ParsedDocument, RawDocument, Section, normalize_doc_text

EDGES_PER_CHUNK = 40


def _edge_text(g: DiagramGraph, labels: dict[str, str], e_idx: int) -> str:
    e = g.edges[e_idx]
    parts = [f"{labels[e.source]} -> {labels[e.target]}"]
    if e.label:
        parts.append(f"on '{e.label}'")
    if e.guard:
        parts.append(f"[{e.guard}]")
    if e.action:
        parts.append(f"/ {e.action}")
    return " ".join(parts)


def describe_graph(g: DiagramGraph, name: str) -> list[str]:
    """Deterministic prose description, split into chunks of at most EDGES_PER_CHUNK edges."""
    labels = {n.id: n.label for n in g.nodes}
    kind = {"state": "State", "activity": "Activity", "sequence": "Sequence"}.get(
        g.diagram_type, "Diagram"
    )
    nodes = ", ".join(n.label for n in g.nodes if n.kind not in {"initial_or_final"})
    head = f"{kind} diagram {name}. {'Participants' if g.diagram_type == 'sequence' else 'Elements'}: {nodes}."
    out: list[str] = []
    for start in range(0, max(1, len(g.edges)), EDGES_PER_CHUNK):
        lines = [
            _edge_text(g, labels, i)
            for i in range(start, min(len(g.edges), start + EDGES_PER_CHUNK))
        ]
        body = (
            (head + "\n" if start == 0 else f"{kind} diagram {name} (continued).\n")
            + ("Transitions:\n" if g.diagram_type == "state" else "Flow:\n")
            + "\n".join(f"- {ln}" for ln in lines)
        )
        out.append(body)
    return out


def parse_puml(raw: RawDocument, artifact_id: str | None = None) -> ParsedDocument:
    if len(raw.data) > MAX_BYTES:
        raise DocumentTooLargeError(f"{raw.uri}: too large")
    source = normalize_doc_text(raw.data.decode("utf-8", errors="replace"))
    aid = artifact_id or f"file:{raw.uri}"
    graphs = parse_puml_source(source, aid)  # raises PumlSecurityError for forbidden constructs
    warnings: list[str] = []
    if not graphs:
        warnings.append("no_startuml_block")
    artifact = Artifact(
        id=aid,
        kind="puml",
        title=raw.uri.rsplit("/", 1)[-1],
        uri=raw.uri,
        version=raw.version,
        content_hash=content_hash(raw.data),
        fetched_at=raw.fetched_at,
        metadata={**raw.metadata, "source": source},
    )
    text = ""
    sections: list[Section] = []
    chunks = []
    for gi, g in enumerate(graphs):
        n_bad = unsupported_syntax(g)
        if n_bad:
            warnings.append(f"unsupported_syntax:{n_bad}:{g.artifact_id}")
        sid = f"diagram-{gi + 1}"
        sec_start = len(text)
        pieces = describe_graph(g, artifact.title)
        sec_text = ""
        for pi, piece in enumerate(pieces):
            start = len(text)
            text += piece + "\n\n"
            sec_text += piece + "\n\n"
            sec = Section(
                id=sid,
                path=["Diagram", sid],
                level=2,
                start=sec_start,
                end=len(text),
                text=sec_text,
            )
            chunk = _make_chunk(
                artifact, sec, pi + 1, piece, (start, start + len(piece)), "diagram"
            )
            chunk.source_ref = chunk.source_ref.model_copy(update={"element_id": g.artifact_id})
            chunks.append(chunk)
        sections.append(
            Section(
                id=sid,
                path=["Diagram", sid],
                level=2,
                start=sec_start,
                end=len(text),
                text=sec_text,
            )
        )
    return ParsedDocument(
        artifact=artifact,
        text=text,
        sections=sections,
        chunks=chunks,
        diagrams=graphs,
        warnings=warnings,
    )
