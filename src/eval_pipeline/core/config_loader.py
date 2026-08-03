"""Config Loader: parses and validates a project's eval_config.yaml.

PRD.md §6 (Error states & edge cases) requires: "Missing/malformed
eval_config.yaml -> harness refuses to run, clear error naming the file
and line, not a stack trace." This module is the enforcement point for
that requirement — every failure path here raises ConfigError with a
message that names the file and, where possible, the specific field or
line that's wrong.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from eval_pipeline.core.models import EvalConfig


class ConfigError(ValueError):
    """Raised for any problem loading or validating an eval_config.yaml.

    Always carries a human-readable message naming the file path and the
    specific problem — callers (the CLI) should be able to print
    str(exc) directly and have it be immediately actionable.
    """


def load_config(path: Path) -> EvalConfig:
    """Load and validate a project's eval_config.yaml.

    Raises:
        ConfigError: if the file doesn't exist, isn't valid YAML, or
            doesn't match the EvalConfig schema (missing fields, wrong
            types, empty case list, duplicate case ids, etc).
    """
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    if not path.is_file():
        raise ConfigError(f"Config path exists but is not a file: {path}")

    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Could not read config file {path}: {exc}") from exc

    try:
        raw_data: Any = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        # yaml.YAMLError's own message already includes line/column info
        # when available (e.g. "line 12, column 5") — surface it directly
        # rather than re-deriving our own line number.
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc

    if raw_data is None:
        raise ConfigError(f"Config file {path} is empty.")
    if not isinstance(raw_data, dict):
        raise ConfigError(
            f"Config file {path} must contain a YAML mapping at the top "
            f"level (project, config_version, cases), got {type(raw_data).__name__}."
        )

    try:
        return EvalConfig.model_validate(raw_data)
    except ValidationError as exc:
        # Reformat pydantic's error list into one message per field so
        # each problem names exactly which field is wrong, rather than
        # dumping pydantic's raw (fairly noisy) exception text.
        problems = []
        for error in exc.errors():
            field_path = ".".join(str(loc) for loc in error["loc"]) or "<root>"
            problems.append(f"  - {field_path}: {error['msg']}")
        problems_text = "\n".join(problems)
        raise ConfigError(
            f"Config file {path} failed validation:\n{problems_text}"
        ) from exc
