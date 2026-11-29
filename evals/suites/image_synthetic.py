"""SYNTHETIC image-pipeline suite: does the OCR cross-check catch fabricated labels?

A scripted fake backend plays the vision model: it returns the true graph of each corpus diagram
(from the PUML parser) with seeded corruption. Perfect fake OCR supplies the true label text. This
measures the *guard* (hallucination detection, no false flags on honest labels, tolerance to OCR
noise), NOT any real model's accuracy; real VLM runs need keys and are recorded later (PROGRESS.md).
PNGs rendered from PUML are idealised, so image-extraction results will be optimistic."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from evals.stats import wilson_interval
from evals.types import EvalResult, MetricValue
from specwright.core.models import DiagramGraph
from specwright.ingest.images.ocr import FakeOcr
from specwright.ingest.images.pipeline import ImagePipeline
from specwright.ingest.puml.parser import parse_puml_source
from specwright.ingest.types import RawDocument
from specwright.llm.cache import CacheMode, ResponseCache
from specwright.llm.gateway import Gateway
from specwright.llm.profiles import ModelsConfig
from specwright.llm.prompts import PromptStore
from specwright.llm.types import BackendRequest, RawCompletion

ROOT = Path(__file__).resolve().parents[2]
PUML = ROOT / "bench" / "corpus" / "v1" / "files" / "puml"
SEEDS = 20
HALLUCINATIONS = [
    "Quantum review",
    "Blockchain settlement",
    "Escalation to moderator",
    "Drone handover",
]


def _typo(label: str, rng: random.Random) -> str:
    """One OCR-style character error in a label long enough to survive it."""
    if len(label) < 6:
        return label
    i = rng.randrange(1, len(label) - 1)
    return label[:i] + label[i + 1 :]  # drop one character


class CorruptingVlm:
    """Plays the VLM. Records exactly what it fabricated so detection can be scored."""

    def __init__(self, gold: DiagramGraph, seed: int) -> None:
        rng = random.Random(seed)  # noqa: S311 - not security
        self.fabricated: list[str] = []
        self.typoed: list[str] = []
        nodes = [{"id": n.id, "label": n.label} for n in gold.nodes if n.kind != "initial_or_final"]
        ids = {n["id"] for n in nodes}
        edges = [
            {"source": e.source, "target": e.target, "label": e.label or ""}
            for e in gold.edges
            if e.source in ids and e.target in ids
        ]
        for lab in rng.sample(HALLUCINATIONS, rng.randint(1, 2)):  # fabricate nodes
            nodes.append({"id": f"X{len(nodes)}", "label": lab})
            self.fabricated.append(lab)
        for n in rng.sample(
            nodes[: len(nodes) - len(self.fabricated)], min(3, len(nodes))
        ):  # OCR-noise typos
            noisy = _typo(n["label"], rng)
            if noisy != n["label"]:
                self.typoed.append(noisy)
                n["label"] = noisy
        self.reply = {"nodes": nodes, "edges": edges}

    def complete(self, request: BackendRequest) -> RawCompletion:
        body: Any = (
            {"kind": "state", "confidence": 0.9}
            if request.schema_name == "ImageClassification"
            else self.reply
        )
        return RawCompletion(text=json.dumps(body), prompt_tokens=10, completion_tokens=10)


def _gateway(backend: CorruptingVlm, tmp: Path) -> Gateway:
    cfg = ModelsConfig.model_validate(
        {
            "active_profile": "p",
            "profiles": {"p": {"default": "fake/vlm", "vision": "fake/vlm"}},
            "models": {
                "fake/vlm": {"structured": "json_schema", "vision": True, "context_window": 64000}
            },
        }
    )
    return Gateway(cfg, backend, ResponseCache(tmp, CacheMode.OFF), sleep=lambda _s: None)


def run(config: dict[str, Any] | None = None) -> EvalResult:
    import tempfile

    items: list[dict[str, Any]] = []
    fab_total = fab_caught = typo_total = typo_flagged = honest_total = honest_flagged = 0
    with tempfile.TemporaryDirectory() as tmp:
        for puml in sorted(PUML.glob("*_lifecycle.puml")):  # the two state diagrams
            gold = parse_puml_source(puml.read_text(encoding="utf-8"), puml.name)[0]
            true_labels = [n.label for n in gold.nodes if n.kind != "initial_or_final"] + [
                e.label for e in gold.edges if e.label
            ]
            for seed in range(SEEDS):
                vlm = CorruptingVlm(gold, seed)
                pipe = ImagePipeline(
                    _gateway(vlm, Path(tmp)), FakeOcr(true_labels), PromptStore(ROOT / "prompts")
                )
                res = pipe.process(
                    RawDocument(
                        uri=f"{puml.stem}.png", data=b"\x89PNG-fake", mime="image/png", version="v"
                    )
                )
                flagged = set(res.unmatched_labels)
                fab_total += len(vlm.fabricated)
                fab_caught += sum(f in flagged for f in vlm.fabricated)
                typo_total += len(vlm.typoed)
                typo_flagged += sum(t in flagged for t in vlm.typoed)
                honest = [
                    lab
                    for lab in (n.label for n in (res.graph.nodes if res.graph else []))
                    if lab not in vlm.fabricated and lab not in vlm.typoed
                ]
                honest_total += len(honest)
                honest_flagged += sum(lab in flagged for lab in honest)
                if any(f not in flagged for f in vlm.fabricated):
                    items.append(
                        {
                            "diagram": puml.stem,
                            "seed": seed,
                            "missed": [f for f in vlm.fabricated if f not in flagged],
                        }
                    )
    lo, hi = wilson_interval(fab_caught, fab_total)
    return EvalResult(
        suite="image_synthetic",
        metrics={
            "fabricated_labels_flagged": MetricValue(
                value=fab_caught / fab_total,
                k=fab_caught,
                n=fab_total,
                ci_low=lo,
                ci_high=hi,
                note="synthetic: guard, not a model",
            ),
            "honest_labels_falsely_flagged": MetricValue(
                value=honest_flagged / honest_total,
                k=honest_flagged,
                n=honest_total,
                note="synthetic; lower is better",
            ),
            "ocr_noise_labels_falsely_flagged": MetricValue(
                value=typo_flagged / typo_total,
                k=typo_flagged,
                n=typo_total,
                note="synthetic; one-char typos must not be flagged",
            ),
        },
        per_item=items,
        meta={
            "synthetic": True,
            "seeds": SEEDS,
            "note": "fake VLM + fake OCR; real model runs need keys; PNGs are idealised",
        },
    )
