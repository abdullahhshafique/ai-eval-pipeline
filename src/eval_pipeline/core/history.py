"""Run History Store: append-only local storage for past runs.

Architecture.md §3 specifies flat JSON files under `eval_runs/<project>/`
as the initial store, with SQLite flagged as a fallback if that proves
insufficient (PRD §10, still open). Phase 1 needs three things from it:
store a run, list runs, retrieve the most recent one as a baseline
candidate.

Layout:

    eval_runs/<project>/<UTC-timestamp>.json

Runs are keyed by timestamp because that makes recency orderable by
filename alone, without opening every file. Per-project subdirectories
keep one repo's runs from colliding with another's when several projects
share a checkout.

`get_baseline()` exists here because Phases.md lists baseline retrieval
as Phase 1 work, but nothing in Phase 1 calls it — Phase 3 owns
comparison and gating, and Rules.md §11 forbids adding gating behavior
without a separate explicit decision. This function only answers "what
was the last run", it does not judge it.
"""

from __future__ import annotations

import logging
from datetime import UTC
from pathlib import Path

from eval_pipeline.core.models import RunRecord

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_DIR = Path("eval_runs")

# ':' is illegal in Windows filenames and awkward everywhere, so the
# ISO-8601 timestamp is flattened for use as a filename.
_TIMESTAMP_FORMAT = "%Y-%m-%dT%H-%M-%S-%fZ"


class HistoryError(RuntimeError):
    """Raised when a run can't be stored or a stored run can't be read.

    Message always names the path involved, matching the Config Loader's
    convention (PRD §6) so CLI-level error output is consistent.
    """


def _project_dir(history_dir: Path, project: str) -> Path:
    # A project name with a path separator would let a config escape the
    # history directory; refuse rather than silently writing elsewhere.
    if "/" in project or "\\" in project or project in (".", ".."):
        raise HistoryError(
            f"Project name {project!r} is not usable as a directory name."
        )
    return history_dir / project


def save_run(
    record: RunRecord,
    *,
    history_dir: Path = DEFAULT_HISTORY_DIR,
) -> Path:
    """Append one run to the history store.

    Named to match Architecture.md §3's declared interface. Returns the
    written path (rather than None as the doc sketches) so the CLI can
    tell the user where the run landed.

    Returns:
        The path the run was written to.

    Raises:
        HistoryError: the directory or file could not be written.
    """
    timestamp = record.aggregate.run_timestamp
    if timestamp.tzinfo is None:
        # Aggregator stamps UTC; a naive value would sort inconsistently
        # against timezone-aware ones, so normalize rather than guess.
        timestamp = timestamp.replace(tzinfo=UTC)

    target_dir = _project_dir(history_dir, record.aggregate.project)
    filename = f"{timestamp.astimezone(UTC).strftime(_TIMESTAMP_FORMAT)}.json"
    path = target_dir / filename

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
    except OSError as exc:
        raise HistoryError(f"Could not write run history to {path}: {exc}") from exc

    logger.info(
        "saved run",
        extra={
            "project": record.aggregate.project,
            "case_id": None,
            "path": str(path),
        },
    )
    return path


def list_runs(
    project: str,
    *,
    history_dir: Path = DEFAULT_HISTORY_DIR,
) -> list[Path]:
    """Return stored run paths for a project, oldest first.

    An unknown project or absent history directory yields an empty list
    rather than raising — "no runs yet" is a normal state on a first run,
    not an error.
    """
    target_dir = _project_dir(history_dir, project)
    if not target_dir.is_dir():
        return []
    # Filenames are fixed-width UTC timestamps, so lexicographic sort is
    # chronological.
    return sorted(target_dir.glob("*.json"))


def load_run(path: Path) -> RunRecord:
    """Read one stored run back into a RunRecord.

    Raises:
        HistoryError: the file is missing, unreadable, or not a valid
            serialized RunRecord.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HistoryError(f"Could not read run history file {path}: {exc}") from exc

    try:
        return RunRecord.model_validate_json(raw)
    except ValueError as exc:
        # Covers both malformed JSON and JSON that doesn't match the
        # schema — e.g. a file written by an older, incompatible version.
        raise HistoryError(
            f"Run history file {path} is not a valid run record: {exc}"
        ) from exc


def get_baseline(
    project: str,
    *,
    history_dir: Path = DEFAULT_HISTORY_DIR,
) -> RunRecord | None:
    """Return the most recent stored run for a project, or None if there
    are no stored runs yet.

    Phase 3 uses this as the comparison baseline for regression gating. It
    intentionally performs no comparison itself.
    """
    runs = list_runs(project, history_dir=history_dir)
    if not runs:
        return None
    return load_run(runs[-1])


def _baseline_path(project: str, history_dir: Path) -> Path:
    return _project_dir(history_dir, project) / "baseline.json"


def set_baseline(
    record: RunRecord,
    *,
    history_dir: Path = DEFAULT_HISTORY_DIR,
) -> Path:
    """Record `record` as the canonical CI baseline for its project.

    This is a deliberate, explicit action (the CLI's `--save-baseline` flag
    or the first-ever CI run), distinct from `save_run`'s append-only
    history. The baseline file lives next to — but separate from — the
    timestamped run files so `list_runs`' glob (`*.json`) never picks it up
    as if it were an ordinary run.
    """
    path = _baseline_path(record.aggregate.project, history_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
    except OSError as exc:
        raise HistoryError(f"Could not write baseline to {path}: {exc}") from exc
    return path


def get_pinned_baseline(
    project: str,
    *,
    history_dir: Path = DEFAULT_HISTORY_DIR,
) -> RunRecord | None:
    """Return the explicitly-set CI baseline for a project, or None if none
    has been pinned (distinct from `get_baseline`, which returns the most
    recent run). CI gating reads this so the comparison point only changes
    when a human (or the first-ever CI run) deliberately moves it.
    """
    path = _baseline_path(project, history_dir)
    if not path.is_file():
        return None
    return load_run(path)


def clear_baseline(
    project: str,
    *,
    history_dir: Path = DEFAULT_HISTORY_DIR,
) -> bool:
    """Remove a project's pinned baseline. Returns True if one was removed."""
    path = _baseline_path(project, history_dir)
    if not path.is_file():
        return False
    path.unlink()
    return True
