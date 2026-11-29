"""Deterministic synthetic-data generators (seeded Python, never an LLM).

Everything produced here is `synthetic`: it exercises parsers and plumbing and is never benchmark
gold (see docs/PROGRESS.md, "Data plan"). Output must be a pure function of the seed."""

GENERATOR_VERSION = "1"
