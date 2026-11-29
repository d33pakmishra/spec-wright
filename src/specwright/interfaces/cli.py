"""Typer CLI. Phase 0 ships ``doctor`` and ``version`` only."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from specwright import __version__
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
