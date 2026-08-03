"""The evalctl command-line interface (Phase 1).

Exposes `main` (returns an exit code, for tests) and `cli` (the console
script body referenced by pyproject.toml's [project.scripts]). The actual
implementation lives in cli/main.py to keep the package import light.
"""

from eval_pipeline.cli.main import cli, main

__all__ = ["cli", "main"]
