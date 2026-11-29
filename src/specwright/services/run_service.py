"""One entry point for every trigger (PLAN §7A.1): CLI, API, MCP and webhooks all call
``RunService.start(request)``. Phase 1 implements the ``ingest`` workflow; the others arrive later
and fail loudly instead of pretending."""

from __future__ import annotations

import fnmatch
import json
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from specwright import __version__
from specwright.config import ProjectConfig
from specwright.core.fingerprint import sha1_of
from specwright.core.models import RunRequest
from specwright.ingest.connectors.confluence_export import ConfluenceExportConnector
from specwright.ingest.connectors.local import LocalFolderConnector
from specwright.ingest.images.pipeline import ImagePipeline, link_to_section
from specwright.ingest.parsers.registry import Unsupported, parse_document
from specwright.ingest.types import ParsedDocument
from specwright.knowledge.store import Store


class NotImplementedWorkflowError(NotImplementedError):
    pass


@dataclass
class RunResult:
    run_id: str
    workflow: str
    counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    manifest_path: Path | None = None

    @property
    def ok(self) -> bool:
        return not self.errors


def feature_tags(uri: str, config: ProjectConfig) -> list[str]:
    return sorted(
        name for name, f in config.features.items() if any(fnmatch.fnmatch(uri, g) for g in f.globs)
    )


def new_run_id(request: RunRequest) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"r_{stamp}_{sha1_of(request.model_dump_json() + stamp)[5:11]}"


class RunService:
    def __init__(
        self,
        config: ProjectConfig,
        store: Store,
        *,
        base_dir: Path = Path("."),
        image_pipeline: ImagePipeline | None = None,
    ) -> None:
        self.config, self.store, self.base_dir = config, store, base_dir
        self.images = image_pipeline

    def start(self, request: RunRequest) -> RunResult:
        if request.workflow == "ingest":
            return self._ingest(request)
        raise NotImplementedWorkflowError(
            f"workflow {request.workflow!r} is not implemented yet (Phase 2+ per PLAN §10)"
        )

    # ------------------------------------------------------------------ ingest
    def _ingest(self, request: RunRequest) -> RunResult:
        t0 = time.monotonic()
        run_id = new_run_id(request)
        res = RunResult(run_id=run_id, workflow="ingest")
        counts: Counter[str] = Counter()
        present: set[str] = set()
        parents: list[ParsedDocument] = []  # pages seen this run, to link their images
        force = self.store.meta("features_hash") != self.config.features_hash()
        for src in self.config.sources:
            conn: LocalFolderConnector | ConfluenceExportConnector
            if src.type == "folder":
                conn = LocalFolderConnector(self.base_dir / src.path, src.include)
            elif src.type == "confluence_export":
                conn = ConfluenceExportConnector(self.base_dir / src.path)
            else:
                res.errors.append(f"source type {src.type!r} is not supported yet")
                continue
            for raw in conn.fetch():
                if (
                    request.scope.artifact_ids
                    and f"file:{raw.uri}" not in request.scope.artifact_ids
                ):
                    continue
                try:
                    if raw.mime.startswith("image/"):
                        if self.images is None:
                            raise Unsupported(
                                f"{raw.uri}: image skipped (run with --images to enable the pipeline)"
                            )
                        parent = next((p for p in parents if link_to_section(p, raw.uri)), None)
                        parsed = self.images.to_document(raw, self.images.process(raw), parent)
                    else:
                        parsed = parse_document(raw)
                        parents.append(parsed)
                    parsed.artifact.metadata["features"] = feature_tags(raw.uri, self.config)
                    parsed.artifact.metadata["source_root"] = src.path
                except Unsupported as exc:
                    counts["skipped"] += 1
                    res.skipped.append(str(exc))
                    self.store.log_event(run_id, f"file:{raw.uri}", "skipped", str(exc))
                    continue
                except Exception as exc:  # partial failure: one document never stops the rest
                    counts["error"] += 1
                    msg = f"{raw.uri}: {type(exc).__name__}: {exc}"
                    res.errors.append(msg)
                    self.store.log_event(run_id, f"file:{raw.uri}", "error", msg)
                    continue
                present.add(parsed.artifact.id)
                counts[self.store.upsert(parsed, run_id, force=force)] += 1
                res.warnings += [f"{raw.uri}: {w}" for w in parsed.warnings]
            res.skipped += conn.skipped
        # a scoped or failed run must never soft-delete documents it did not fully see
        complete = not request.scope.artifact_ids and not res.errors
        gone = self.store.mark_removed(present, run_id) if complete else []
        if gone:
            counts["removed"] += len(gone)
        self.store.set_meta("features_hash", self.config.features_hash())
        res.counts = dict(counts)
        res.manifest_path = self._write_manifest(request, res, time.monotonic() - t0)
        return res

    def _write_manifest(self, request: RunRequest, res: RunResult, seconds: float) -> Path:
        tracker: dict[str, Any] = (
            self.images.gw.tracker.summary()
            if self.images
            else {"tokens": 0, "live_usd": 0.0, "recorded_usd": 0.0}
        )
        out = (
            self.base_dir
            / str(self.config.output.get("dir", "out/"))
            / self.config.project
            / res.run_id
        )
        out.mkdir(parents=True, exist_ok=True)
        manifest: dict[str, Any] = {
            "run_id": res.run_id,
            "workflow": res.workflow,
            "request": request.model_dump(),
            "config_hash": self.config.config_hash(),
            "specwright_version": __version__,
            "counts": res.counts,
            "errors": res.errors,
            "warnings": res.warnings,
            "skipped": res.skipped,
            "duration_s": round(seconds, 3),
            "tokens": tracker["tokens"],
            "usd": tracker["live_usd"],  # 0 unless the image pipeline made live calls
            "recorded_usd": tracker["recorded_usd"],
        }
        path = out / "manifest.json"
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        latest = out.parent / "latest"
        if latest.is_symlink() or latest.exists():
            latest.unlink()
        latest.symlink_to(out.name)
        return path
