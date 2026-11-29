"""Image pipeline (PLAN §5.3): classify -> OCR -> typed vision extraction -> OCR cross-check.

* Vision calls go through the gateway with flat, small schemas (PLAN §0A.11).
* OCR text is untrusted (an injection vector, PLAN §0A.8): it is always delimited as data.
* **Cross-check:** every extracted label must fuzzy-match an OCR span; unmatched labels lower
  confidence and are flagged (hallucination guard).
* **Degradation:** no vision model configured => OCR-only (labels without edges, low confidence,
  recorded in warnings). It never crashes."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from specwright.core.fingerprint import content_hash, normalize_text
from specwright.core.models import Artifact, DiagramEdge, DiagramGraph, DiagramNode
from specwright.ingest.chunking import _make_chunk
from specwright.ingest.images.ocr import OcrEngine, OcrSpan
from specwright.ingest.parsers.puml import describe_graph
from specwright.ingest.types import ParsedDocument, RawDocument, Section
from specwright.llm.gateway import Gateway
from specwright.llm.profiles import TaskNotConfiguredError
from specwright.llm.prompts import PromptStore
from specwright.llm.types import LLMError, Message, image_part

ImageKind = Literal[
    "flowchart", "sequence", "state", "er", "wireframe", "screenshot", "table", "photo", "other"
]
GRAPH_KINDS = {"flowchart", "sequence", "state"}
MATCH_THRESHOLD = 80
MIN_LABEL_LEN = 2
MAX_IMAGE_BYTES = 10 * 1024 * 1024


class ImageClassification(BaseModel):
    kind: ImageKind
    confidence: float = Field(ge=0.0, le=1.0)


class GNode(BaseModel):
    id: str
    label: str


class GEdge(BaseModel):
    source: str
    target: str
    label: str = ""


class GraphExtraction(BaseModel):
    nodes: list[GNode]
    edges: list[GEdge]


class ImageDescription(BaseModel):
    summary: str
    visible_text: list[str] = Field(default_factory=list)


def label_matches_ocr(label: str, ocr_texts: list[str], threshold: int = MATCH_THRESHOLD) -> bool:
    """Fuzzy containment of a label in any OCR span (or the concatenation of all of them, for
    labels OCR split across lines). Pure and deterministic."""
    want = normalize_text(label)
    if len(want) < MIN_LABEL_LEN:
        return True  # single characters carry no signal either way
    haystacks = [normalize_text(t) for t in ocr_texts] + [normalize_text(" ".join(ocr_texts))]
    return any(h and fuzz.partial_ratio(want, h) >= threshold for h in haystacks)


@dataclass
class ImageResult:
    kind: ImageKind
    graph: DiagramGraph | None
    description: str
    unmatched_labels: list[str] = field(default_factory=list)
    n_labels: int = 0
    degraded: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def hallucination_rate(self) -> float:
        return len(self.unmatched_labels) / self.n_labels if self.n_labels else 0.0


def _ocr_block(spans: list[OcrSpan]) -> str:
    return "\n".join(s.text for s in spans) or "(no text recognised)"


class ImagePipeline:
    def __init__(
        self, gateway: Gateway, ocr: OcrEngine, prompts: PromptStore | None = None
    ) -> None:
        self.gw, self.ocr, self.prompts = gateway, ocr, prompts or PromptStore()

    # ------------------------------------------------------------------ steps
    def _messages(
        self, node: str, image: bytes, mime: str, **vars_: str
    ) -> tuple[list[Message], str]:
        prompt = self.prompts.load(node, 1)
        ocr_text = vars_.pop("ocr_text")
        msgs = prompt.render(vars_, untrusted={"ocr_text": ocr_text})
        user = msgs[1]["content"]
        assert isinstance(user, str)
        msgs[1] = {
            "role": "user",
            "content": [{"type": "text", "text": user}, image_part(image, mime)],
        }
        return msgs, prompt.prompt_id

    def process(self, raw: RawDocument) -> ImageResult:
        if len(raw.data) > MAX_IMAGE_BYTES:
            raise ValueError(f"{raw.uri}: image exceeds {MAX_IMAGE_BYTES} bytes")
        spans = self.ocr.read(raw.data)
        texts = [s.text for s in spans]
        try:
            self.gw.model_for("vision")
        except TaskNotConfiguredError:
            return self._ocr_only(raw, spans, "no vision model configured")
        try:
            msgs, pid = self._messages(
                "image_classify", raw.data, raw.mime, ocr_text=_ocr_block(spans)
            )
            cls = self.gw.complete_structured(
                "vision", ImageClassification, msgs, prompt_id=pid, max_tokens=200
            )
            if cls.kind in GRAPH_KINDS:
                msgs, pid = self._messages(
                    "image_extract_graph",
                    raw.data,
                    raw.mime,
                    diagram_kind=cls.kind,
                    ocr_text=_ocr_block(spans),
                )
                ext = self.gw.complete_structured(
                    "vision", GraphExtraction, msgs, prompt_id=pid, max_tokens=2000
                )
                return self._graph_result(raw, cls, ext, texts)
            msgs, pid = self._messages(
                "image_describe",
                raw.data,
                raw.mime,
                image_kind=cls.kind,
                ocr_text=_ocr_block(spans),
            )
            desc = self.gw.complete_structured(
                "vision", ImageDescription, msgs, prompt_id=pid, max_tokens=800
            )
            return ImageResult(
                cls.kind,
                None,
                desc.summary
                + ("\nVisible text: " + "; ".join(desc.visible_text) if desc.visible_text else ""),
            )
        except LLMError as exc:  # budget, cache miss, bad output...: degrade, never crash the run
            return self._ocr_only(raw, spans, f"{type(exc).__name__}: {str(exc)[:80]}")

    def _ocr_only(self, raw: RawDocument, spans: list[OcrSpan], reason: str) -> ImageResult:
        seen: dict[str, None] = {}
        for s in spans:
            seen.setdefault(s.text.strip(), None)
        labels = [t for t in seen if t]
        nodes = [
            DiagramNode(id=f"t{i + 1}", label=t, kind="ocr_text") for i, t in enumerate(labels)
        ]
        graph = (
            DiagramGraph(
                artifact_id=f"file:{raw.uri}",
                diagram_type="other",
                nodes=nodes,
                edges=[],
                extraction_method="vision_llm+ocr",
                confidence=0.2,
            )
            if nodes
            else None
        )
        return ImageResult(
            "other",
            graph,
            "Text recognised in image: " + "; ".join(labels) if labels else "",
            degraded=True,
            warnings=[f"degraded:ocr_only ({reason})"],
            n_labels=len(labels),
        )

    def _graph_result(
        self, raw: RawDocument, cls: ImageClassification, ext: GraphExtraction, ocr: list[str]
    ) -> ImageResult:
        warnings: list[str] = []
        nodes: dict[str, DiagramNode] = {}
        for n in ext.nodes:
            nid = re.sub(r"\s+", "_", n.id.strip()) or f"n{len(nodes) + 1}"
            if nid in nodes:
                warnings.append(f"duplicate_node_id:{nid}")
                continue
            nodes[nid] = DiagramNode(id=nid, label=n.label.strip(), kind=cls.kind)
        edges: list[DiagramEdge] = []
        for e in ext.edges:
            s, t = re.sub(r"\s+", "_", e.source.strip()), re.sub(r"\s+", "_", e.target.strip())
            if s in nodes and t in nodes:
                edges.append(DiagramEdge(source=s, target=t, label=e.label.strip() or None))
            else:
                warnings.append(f"dropped_edge_with_unknown_node:{s}->{t}")
        labels = [n.label for n in nodes.values()] + [e.label for e in edges if e.label]
        unmatched = [lab for lab in labels if not label_matches_ocr(lab, ocr)] if ocr else []
        if not ocr:
            warnings.append("no_ocr_text:cross_check_skipped")
        frac_bad = len(unmatched) / len(labels) if labels else 0.0
        confidence = round(
            max(0.1, cls.confidence * (1.0 - frac_bad)) * (0.9 if not ocr else 1.0), 4
        )
        if unmatched:
            warnings.append(f"labels_not_in_ocr:{len(unmatched)}")
        graph = DiagramGraph(
            artifact_id=f"file:{raw.uri}",
            diagram_type="flowchart" if cls.kind == "flowchart" else cls.kind,
            nodes=list(nodes.values()),
            edges=edges,
            extraction_method="vision_llm+ocr",
            confidence=confidence,
        )
        desc = "\n".join(describe_graph(graph, raw.uri.rsplit("/", 1)[-1]))
        return ImageResult(cls.kind, graph, desc, unmatched, len(labels), False, warnings)

    # ------------------------------------------------------------------ document
    def to_document(
        self, raw: RawDocument, res: ImageResult, parent: ParsedDocument | None = None
    ) -> ParsedDocument:
        aid = f"file:{raw.uri}"
        artifact = Artifact(
            id=aid,
            kind="image",
            title=raw.uri.rsplit("/", 1)[-1],
            uri=raw.uri,
            version=raw.version,
            content_hash=content_hash(raw.data),
            fetched_at=raw.fetched_at,
            metadata={
                **raw.metadata,
                "image_kind": res.kind,
                "degraded": res.degraded,
                "hallucination_rate": round(res.hallucination_rate, 4),
                "parent_artifact": parent.artifact.id if parent else None,
            },
        )
        text = res.description.strip() + "\n" if res.description.strip() else ""
        sections: list[Section] = []
        chunks = []
        if text:
            parent_sec = link_to_section(parent, raw.uri) if parent else None
            sec = Section(
                id="image",
                path=[*(parent_sec.path if parent_sec else []), raw.uri.rsplit("/", 1)[-1]],
                level=2,
                start=0,
                end=len(text),
                text=text,
            )
            sections.append(sec)
            chunk = _make_chunk(
                artifact, sec, 1, text.strip("\n"), (0, len(text.strip("\n"))), "image_desc"
            )
            chunk.source_ref = chunk.source_ref.model_copy(
                update={
                    "section_id": parent_sec.id if parent_sec else "image",
                    "element_id": raw.uri,
                }
            )
            chunks.append(chunk)
        return ParsedDocument(
            artifact=artifact,
            text=text,
            sections=sections,
            chunks=chunks,
            diagrams=[res.graph] if res.graph else [],
            warnings=list(res.warnings),
        )


def link_to_section(parent: ParsedDocument, image_uri: str) -> Section | None:
    """The parent-document section in which the image is referenced (``[image: name]`` marker)."""
    base = image_uri.rsplit("/", 1)[-1]
    m = re.search(
        rf"\[image: [^\]]*{re.escape(base)}[^\]]*\]|\[image: {re.escape(base.rsplit('.', 1)[0])}\]",
        parent.text,
    )
    if not m:
        return None
    return next((s for s in parent.sections if s.start <= m.start() < s.end), None)
