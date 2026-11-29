.PHONY: setup test lint fmt schemas synth eval-smoke eval-full demo demo-local demo-api plantuml-jar bench-render clean
export UV_PYTHON ?= 3.12

setup:            ## uv sync + git hooks
	uv sync
	uv run pre-commit install

test:             ## unit + integration (no network; LLM calls use the replay cache)
	SPECWRIGHT_LLM_CACHE_MODE=replay uv run pytest

lint:             ## ruff + mypy
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

fmt:
	uv run ruff check --fix .
	uv run ruff format .

synth:            ## deterministic multi-format synthetic corpus -> bench/synthetic/ (gitignored)
	uv run python -m bench.tools.synth_corpus

schemas:          ## regenerate schemas/*.json from core/models.py
	uv run python -m specwright.core.schema

eval-smoke:       ## cached, deterministic, no provider needed
	SPECWRIGHT_LLM_CACHE_MODE=replay uv run python -m evals.run --suite smoke

eval-full:        ## live models (needs keys). Not wired up until Phase 2.
	@echo "eval-full needs the generation pipeline (Phase 2+)." && exit 2

demo demo-local demo-api:  ## arrives in Phase 3 (needs a committed replay cache)
	@echo "'make $@' is not implemented yet: planned for Phase 3 (PLAN.md section 10)." && exit 2

PLANTUML_VERSION ?= 1.2026.10
plantuml-jar:     ## download a pinned PlantUML jar from Maven Central, verifying its sha1
	uv run python bench/tools/fetch_plantuml.py --version $(PLANTUML_VERSION)

bench-render:     ## render bench/**/*.puml to PNG (SANDBOX security profile)
	uv run python -m bench.tools.render_puml bench/corpus

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache evals/results/*/ out/
