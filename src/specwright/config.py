"""Project configuration (``specwright.yaml``, PLAN §7.5)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field


class SourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str  # folder (Phase 1); confluence_export / testsuite follow
    path: str
    include: list[str] = Field(default_factory=lambda: ["**/*"])
    mapping: str | None = None


class FeatureConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    globs: list[str] = Field(default_factory=list)  # matched against the artifact uri
    labels: list[str] = Field(default_factory=list)  # Confluence labels (Phase 1b)


class ProjectConfig(BaseModel):
    model_config = ConfigDict(extra="allow")  # later phases add keys; unknown ones are kept

    project: str
    sources: list[SourceConfig]
    features: dict[str, FeatureConfig] = Field(default_factory=dict)
    active_profile: str = "free"
    profiles_file: str = "models.yaml"
    retrieval: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=lambda: {"dir": "out/"})
    store: str = ".specwright/store.sqlite3"

    def config_hash(self) -> str:
        raw = json.dumps(self.model_dump(), sort_keys=True, default=str)
        return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()[:16]

    def features_hash(self) -> str:
        raw = json.dumps(
            {k: v.model_dump() for k, v in sorted(self.features.items())}, sort_keys=True
        )
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


def load_project_config(path: Path) -> ProjectConfig:
    return ProjectConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
