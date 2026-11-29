"""Typer CLI: ``doctor``, ``version``, ``init``, ``ingest``, ``search`` (Phase 1)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from specwright import __version__
from specwright.ingest.images.pipeline import ImagePipeline
from specwright.llm.cache import CacheMode, ResponseCache
from specwright.llm.cost import Budget, CostTracker
from specwright.llm.doctor import build_report, probe, warnings
from specwright.llm.gateway import Gateway
from specwright.llm.litellm_backend import LiteLLMBackend
from specwright.llm.profiles import load_models_config
from specwright.llm.prompts import PromptStore

app = typer.Typer(no_args_is_help=True, help="Specwright: agentic test design & maintenance.")
console = Console()


@app.command()
def version() -> None:
    """Print the version."""
    console.print(__version__)


@app.command()
def doctor(
    config: Annotated[Path, typer.Option("--config", help="models.yaml")] = Path("models.yaml"),
    profile: Annotated[str | None, typer.Option(help="Profile to check (default: active)")] = None,
    do_probe: Annotated[
        bool, typer.Option("--probe", help="Live ping each model (costs tokens)")
    ] = False,
    cache_dir: Annotated[Path, typer.Option(help="LLM cache dir")] = Path(".cache/llm"),
) -> None:
    """Check keys, models and capabilities for a profile; optionally probe them live."""
    cfg = load_models_config(config)
    rows = build_report(cfg, profile)
    if do_probe:
        gw = Gateway(
            cfg,
            LiteLLMBackend(),
            ResponseCache(cache_dir, CacheMode.OFF),  # a probe must be a real call
            CostTracker(Budget.from_env()),
            profile=profile,
        )
        rows = probe(gw, rows, PromptStore())
    table = Table(title=f"specwright doctor: profile {profile or cfg.active_profile}")
    for col in ("task", "model", "key", "structured", "vision", "context"):
        table.add_column(col)
    if do_probe:
        table.add_column("probe")
    for r in rows:
        cells = [
            r.task,
            r.model,
            r.key,
            r.structured,
            "yes" if r.vision else "no",
            str(r.context) if r.num_ctx_ok else "NO num_ctx!",
        ]
        table.add_row(*cells, *([r.probe] if do_probe else []))
    console.print(table)
    for w in warnings(rows):
        console.print(f"[yellow]warning:[/yellow] {w}")
    if any(r.key.startswith("MISSING") or not r.num_ctx_ok for r in rows):
        console.print(
            "[yellow]Some models are not usable yet (see key / num_ctx columns).[/yellow]"
        )
        raise typer.Exit(1)


@app.command()
def init(
    path: Annotated[Path, typer.Option(help="where to write the config")] = Path("specwright.yaml"),
    force: Annotated[bool, typer.Option("--force")] = False,
) -> None:
    """Create specwright.yaml from the packaged example."""
    example = Path(__file__).resolve().parents[3] / "specwright.example.yaml"
    if path.exists() and not force:
        console.print(f"[red]{path} exists; use --force[/red]")
        raise typer.Exit(1)
    path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    console.print(f"wrote {path}")


@app.command()
def ingest(
    config: Annotated[Path, typer.Option("--config", help="specwright.yaml")] = Path(
        "specwright.yaml"
    ),
    artifact: Annotated[
        list[str] | None, typer.Option("--artifact", help="limit to artifact ids")
    ] = None,
    strict: Annotated[bool, typer.Option("--strict", help="exit 1 if any document failed")] = False,
    images: Annotated[
        bool, typer.Option("--images", help="run the image pipeline (vision model: costs tokens)")
    ] = False,
) -> None:
    """Ingest the configured sources (incremental: unchanged documents are skipped)."""
    from specwright.config import load_project_config
    from specwright.core.models import RunRequest, Scope
    from specwright.knowledge.store import Store
    from specwright.services.run_service import RunService

    cfg = load_project_config(config)
    store = Store(config.parent / cfg.store)
    pipeline = None
    if images:
        from specwright.ingest.images.ocr import NullOcr, OcrEngine

        models = load_models_config(config.parent / cfg.profiles_file)
        gw = Gateway(
            models,
            LiteLLMBackend(),
            ResponseCache(config.parent / ".cache/llm", CacheMode.from_env()),
            CostTracker(Budget.from_env()),
            profile=cfg.active_profile,
        )
        ocr: OcrEngine
        try:
            from specwright.ingest.images.ocr import RapidOcrEngine

            ocr = RapidOcrEngine()
        except ImportError:
            console.print(
                "[yellow]rapidocr not installed (extra 'vision'): cross-check skipped[/yellow]"
            )
            ocr = NullOcr()
        pipeline = ImagePipeline(gw, ocr, PromptStore(config.parent / "prompts"))
    svc = RunService(cfg, store, base_dir=config.parent, image_pipeline=pipeline)
    res = svc.start(RunRequest(workflow="ingest", scope=Scope(artifact_ids=artifact or [])))
    table = Table(title=f"ingest {res.run_id}")
    table.add_column("outcome")
    table.add_column("count", justify="right")
    for k in ("added", "updated", "unchanged", "removed", "skipped", "error"):
        if res.counts.get(k):
            table.add_row(k, str(res.counts[k]))
    console.print(table)
    for e in res.errors:
        console.print(f"[red]error[/red] {e}")
    for w in res.warnings[:20]:
        console.print(f"[yellow]warning[/yellow] {w}")
    console.print(f"manifest: {res.manifest_path}")
    if res.errors and strict:
        raise typer.Exit(1)


@app.command()
def search(
    query: str,
    config: Annotated[Path, typer.Option("--config")] = Path("specwright.yaml"),
    k: Annotated[int, typer.Option("-k")] = 8,
    feature: Annotated[str | None, typer.Option(help="restrict to a feature")] = None,
) -> None:
    """Hybrid (BM25 + dense, RRF) search over the ingested chunks."""
    from specwright.config import load_project_config
    from specwright.knowledge.retrieval import HybridIndex
    from specwright.knowledge.store import Store

    cfg = load_project_config(config)
    index = HybridIndex(Store(config.parent / cfg.store))
    index.build()
    for hit in index.search(query, k, feature=feature):
        ch = index.chunk(hit.chunk_id)
        console.print(
            f"[bold]{hit.score:.4f}[/bold] {ch.id}  (bm25 #{hit.bm25_rank}, dense #{hit.dense_rank})"
        )
        console.print("   " + " ".join(ch.text.split())[:140])
