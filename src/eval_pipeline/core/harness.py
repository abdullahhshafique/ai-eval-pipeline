"""Harness Core: the orchestrator that turns a config file into a run.

This is Architecture.md §6's critical path, in order:

    load_config()  ->  resolve_scorer()  ->  scorer.run_case(case) per case
                   ->  aggregate()       ->  RunRecord

The Harness Core deliberately knows nothing about what any metric means
(Architecture.md §2, "No project-specific logic in harness core"). It
loads what the config points at, calls the Scorer once per case, and
hands the raw results to the Aggregator along with the specs the Scorer
itself declared. Every piece of domain knowledge stays on the far side
of the Scorer boundary.

What this module does NOT do: decide exit codes, print anything for
humans, or gate on scores. Rules.md §13 makes "a local run always exits
0 regardless of scores" a CLI-level concern, so `run_project()` returns
a record on success and raises only when a run genuinely could not be
executed (bad config, unresolvable Scorer, unknown case id).
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from eval_pipeline.core.aggregator import aggregate
from eval_pipeline.core.config_loader import load_config
from eval_pipeline.core.models import EvalConfig, RawResult, RunRecord, TestCase
from eval_pipeline.core.registry import resolve_scorer
from eval_pipeline.core.scorer import Scorer

logger = logging.getLogger(__name__)


class UnknownCaseError(ValueError):
    """Raised when `--case <id>` names a case that isn't in the config.

    This is a hard stop rather than an empty run: silently scoring zero
    cases would look like a successful run that just happened to find
    nothing, which is exactly the kind of quiet no-op PRD §6 refuses to
    allow (an eval with 0 cases is not a valid signal).
    """


def _select_cases(config: EvalConfig, case_id: str | None) -> list[TestCase]:
    """Return the cases to run — all of them, or just the one requested."""
    if case_id is None:
        return list(config.cases)

    selected = [case for case in config.cases if case.id == case_id]
    if not selected:
        available = ", ".join(sorted(case.id for case in config.cases))
        raise UnknownCaseError(
            f"No test case with id {case_id!r} in project {config.project!r}. "
            f"Available case ids: {available}"
        )
    return selected


def _score_all(scorer: Scorer, cases: list[TestCase], project: str) -> list[RawResult]:
    """Run every case through the Scorer's safety wrapper.

    Always calls `run_case()`, never `score_case()` directly, so a Scorer
    that raises produces one ERROR result and the run continues to the
    next case (PRD §6: a Scorer that throws mid-run must not take down
    the whole run).
    """
    results: list[RawResult] = []
    for case in cases:
        result = scorer.run_case(case)
        # Rules.md §6: every log line carries project and case_id.
        logger.info(
            "scored case",
            extra={
                "project": project,
                "case_id": case.id,
                "status": result.status.value,
            },
        )
        results.append(result)
    return results


def run_project(
    config_path: Path,
    *,
    case_id: str | None = None,
    run_timestamp: datetime | None = None,
) -> RunRecord:
    """Execute a full eval run for one project.

    Args:
        config_path: path to the project's eval_config.yaml.
        case_id: if given, run only this one case (debug use). The
            resulting aggregate is computed over that single case, which
            is why the CLI does not persist single-case runs to history.
        run_timestamp: overrides the report's timestamp; defaults to now
            (UTC) inside the Aggregator. Tests pass a fixed value.

    Returns:
        A RunRecord holding the AggregateReport and every RawResult.

    Raises:
        ConfigError: the config is missing, malformed, or invalid.
        ScorerResolutionError: the config's `scorer:` path doesn't
            resolve to a usable Scorer.
        UnknownCaseError: `case_id` names a case not in the config.
        EmptyResultSetError: no results to aggregate. Unreachable in
            practice — EvalConfig requires a non-empty case list and
            _select_cases raises on an unmatched id — but the Aggregator
            enforces it independently rather than trusting callers.
    """
    config = load_config(config_path)
    logger.info(
        "loaded config",
        extra={
            "project": config.project,
            "case_id": None,
            "config_version": config.config_version,
            "case_count": len(config.cases),
        },
    )

    scorer = resolve_scorer(config.scorer)
    cases = _select_cases(config, case_id)
    results = _score_all(scorer, cases, config.project)

    report = aggregate(
        project=config.project,
        config_version=config.config_version,
        results=results,
        # The Scorer's own declaration of how its metrics aggregate —
        # the harness never guesses this (PRD §6).
        metric_specs=scorer.metric_specs,
        run_timestamp=run_timestamp,
    )
    logger.info(
        "run complete",
        extra={
            "project": config.project,
            "case_id": None,
            "total_cases": report.total_cases,
            "pass_rate": report.pass_rate,
            "error_count": report.error_count,
        },
    )
    return RunRecord(aggregate=report, results=results)
