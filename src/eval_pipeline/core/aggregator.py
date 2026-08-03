"""The Aggregator: central, project-agnostic statistics computation.

Rules.md §7 calls this "the most safety-critical code in the system" —
a bug here silently corrupts every downstream project's numbers, since
every project's report passes through the same functions.

Architecture.md §3 requires this module to be pure functions with no I/O.
That's deliberate: it makes every function here trivially testable with
hand-constructed inputs and hand-calculated expected outputs (see
tests/core/test_aggregator.py), which is the strongest defense available
against silent corruption.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import UTC, datetime

from eval_pipeline.core.models import (
    AggregateReport,
    AggregationKind,
    CaseStatus,
    MetricAggregate,
    MetricSpec,
    RawResult,
)


class EmptyResultSetError(ValueError):
    """Raised when asked to aggregate zero results.

    PRD §6 (Functional Requirements, Error states & edge cases) is
    explicit: an eval with 0 cases is not a valid signal, and the harness
    must refuse to run rather than silently report empty/zero stats.
    """


def _aggregate_one_metric(
    metric_name: str,
    spec: MetricSpec,
    results: list[RawResult],
) -> MetricAggregate | None:
    """Aggregate a single metric across all results that reported it.

    Returns None if no non-error result reported this metric at all —
    callers should skip adding it to the report rather than fabricate a
    zero value for a metric nobody actually produced.
    """
    values: list[float] = []
    for result in results:
        if result.status == CaseStatus.ERROR:
            # An errored case contributed no valid metric data — it must
            # not silently count as e.g. "task_completed=False", which
            # would conflate a broken Scorer with a genuine failed case
            # (Rules.md §5: error and fail are never conflated).
            continue
        if metric_name not in result.metrics:
            continue
        raw_value = result.metrics[metric_name]
        values.append(float(raw_value))

    if not values:
        return None

    if spec.kind == AggregationKind.MEAN:
        computed = statistics.mean(values)
    elif spec.kind == AggregationKind.MEDIAN:
        computed = statistics.median(values)
    elif spec.kind == AggregationKind.RATE:
        # RATE treats each value as a 0/1 (or bool-as-float) indicator and
        # reports the fraction that were truthy — e.g. task_completion
        # across 16 cases, or loop_failure_rate.
        computed = sum(1.0 for v in values if v != 0.0) / len(values)
    else:  # pragma: no cover - exhaustive over AggregationKind
        raise ValueError(f"Unknown aggregation kind: {spec.kind!r}")

    return MetricAggregate(
        value=computed, kind=spec.kind, gated=spec.gated, direction=spec.direction
    )


def aggregate(
    project: str,
    config_version: int,
    results: list[RawResult],
    metric_specs: list[MetricSpec],
    *,
    run_timestamp: datetime | None = None,
) -> AggregateReport:
    """Compute an AggregateReport from a run's raw per-case results.

    This is the ONLY place aggregate statistics are computed anywhere in
    the system (Architecture.md §2: "Scorers are dumb, the harness is
    smart"). A Scorer must never call this or replicate its logic.

    Args:
        project: project name, carried through to the report for
            traceability.
        config_version: the EvalConfig.config_version this run was
            executed against — required so historical runs can always be
            tied to the exact test-case shape that produced them.
        results: one RawResult per test case that was run. Must be
            non-empty.
        metric_specs: declares, per metric name, how to aggregate it and
            whether it's CI-gated. A project's Scorer (or its
            registration) supplies these; the Aggregator has no built-in
            knowledge of what any given metric name means.
        run_timestamp: defaults to now (UTC) if not provided.

    Raises:
        EmptyResultSetError: if results is empty (PRD §6).
    """
    if not results:
        raise EmptyResultSetError(
            f"Cannot aggregate zero results for project={project!r}. "
            "An eval run with no cases is not a valid signal — see PRD.md "
            "§6, Error states & edge cases."
        )

    status_counts: dict[CaseStatus, int] = defaultdict(int)
    for result in results:
        status_counts[result.status] += 1

    total = len(results)
    pass_count = status_counts[CaseStatus.PASS]
    fail_count = status_counts[CaseStatus.FAIL]
    error_count = status_counts[CaseStatus.ERROR]

    # Pass-rate is computed over ALL cases, including errors in the
    # denominator — an errored case is not a pass, and hiding it from the
    # denominator would inflate the rate. This mirrors how error_count is
    # always reported separately rather than excluded from totals.
    pass_rate = pass_count / total

    metrics: dict[str, MetricAggregate] = {}
    for spec in metric_specs:
        aggregated = _aggregate_one_metric(spec.name, spec, results)
        if aggregated is not None:
            metrics[spec.name] = aggregated

    return AggregateReport(
        project=project,
        run_timestamp=run_timestamp or datetime.now(UTC),
        config_version=config_version,
        total_cases=total,
        pass_count=pass_count,
        fail_count=fail_count,
        error_count=error_count,
        pass_rate=pass_rate,
        metrics=metrics,
    )
