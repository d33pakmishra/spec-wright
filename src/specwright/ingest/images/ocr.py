"""OCR engines behind a small protocol. The real engine (rapidocr, extra ``vision``) is optional;
tests and synthetic evals use :class:`FakeOcr`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class OcrSpan:
    text: str
    score: float = 1.0
    bbox: tuple[int, int, int, int] | None = None  # x0, y0, x1, y1


class OcrEngine(Protocol):
    name: str

    def read(self, image: bytes) -> list[OcrSpan]: ...


class NullOcr:
    name = "none"

    def read(self, image: bytes) -> list[OcrSpan]:
        return []


class FakeOcr:
    """Returns a fixed list of strings regardless of the image (tests, synthetic evals)."""

    name = "fake"

    def __init__(self, texts: list[str]) -> None:
        self._texts = texts

    def read(self, image: bytes) -> list[OcrSpan]:
        return [OcrSpan(t) for t in self._texts]


class RapidOcrEngine:  # pragma: no cover - needs the `vision` extra and onnx models
    name = "rapidocr"

    def __init__(self) -> None:
        from rapidocr_onnxruntime import RapidOCR

        self._ocr = RapidOCR()

    def read(self, image: bytes) -> list[OcrSpan]:
        result, _ = self._ocr(image)
        spans = []
        for box, text, score in result or []:
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            spans.append(
                OcrSpan(
                    str(text),
                    float(score),
                    (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))),
                )
            )
        return spans
