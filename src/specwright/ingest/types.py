"""Ingestion data types. Parsers are pure: bytes in, :class:`ParsedDocument` out."""

from __future__ import annotations

import unicodedata
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from specwright.core.models import Artifact, Chunk, DiagramGraph

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class RawDocument(BaseModel):
    """What a connector hands to the parsers."""

    model_config = ConfigDict(extra="forbid")

    uri: str
    data: bytes
    mime: str
    version: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    # parsers copy this into the Artifact: they never read the clock, so parsing is deterministic
    fetched_at: datetime = Field(default=EPOCH)


class Section(BaseModel):
    """A heading-delimited span of the normalised document text ``[start, end)``."""

    model_config = ConfigDict(extra="forbid")

    id: str  # slug path, e.g. "returns/refund-rules"
    path: list[str]
    level: int
    start: int
    end: int
    text: str


class ApiParam(BaseModel):
    """A constrained input of an API operation. Feeds BVA/EP directly, no LLM (PLAN §5.2)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    location: str  # path | query | header | body
    type: str
    required: bool = False
    minimum: float | int | None = None
    maximum: float | int | None = None
    exclusive_minimum: bool = False
    exclusive_maximum: bool = False
    min_length: int | None = None
    max_length: int | None = None
    pattern: str | None = None
    enum: list[Any] | None = None
    nullable: bool = False
    description: str = ""


class ApiResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    description: str = ""
    error_codes: list[str] = Field(default_factory=list)


class ApiOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: str
    method: str
    path: str
    summary: str = ""
    params: list[ApiParam] = Field(default_factory=list)
    responses: list[ApiResponse] = Field(default_factory=list)


class ParsedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact: Artifact
    text: str  # normalised text; all spans index into it
    sections: list[Section] = Field(default_factory=list)
    chunks: list[Chunk] = Field(default_factory=list)
    diagrams: list[DiagramGraph] = Field(default_factory=list)
    api_ops: list[ApiOperation] = Field(default_factory=list)
    warnings: list[str] = Field(
        default_factory=list
    )  # e.g. hidden_html_stripped, unsupported syntax


def normalize_doc_text(text: str) -> str:
    """NFC, LF newlines, no NULs/BOM. Spans and quotes are defined against this form."""
    t = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    return t.replace("\x00", "").lstrip("﻿")
