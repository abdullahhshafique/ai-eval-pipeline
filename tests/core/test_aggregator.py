"""Tests for the Aggregator — Rules.md §7 requires this module to carry
the highest test coverage in the repo, since a bug here silently
corrupts every downstream project's numbers.

Phase 0's Definition of Done (Phases.md) specifically calls out: empty
result set, all-error run, and single-case run as required edge cases.
Each has an explicit test below, plus a hand-calculated correctness
check against known values.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from eval_pipeline.core.aggregator import EmptyResultSetError, aggregate
from eval_pipeline.core.models import (
    AggregationKind,
    CaseStatus,
    MetricSpec,
    RawResult,
)

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _result(
    case_id: str,
    status: CaseStatus = CaseStatus.PASS,
    metrics: dict[str, bool | int | float] | None = None,
    error_detail: str | None = None,
) -> RawResult:
    return RawResult(
        case_id=case_id,
        status=status,
        metrics=metrics or {},
        error_detail=error_detail,
    )


class TestHandCalculatedCorrectness:
    """The Phase 0 exit criterion (Phases.md): 'Aggregator correctly
    computes stats from a hand-constructed list of RawResults in a test,
    matching hand-calculated expected values exactly.'"""

    def test_matches_hand_calculated_values(self) -> None:
        # 4 cases: 1 pass, 2 fail, 1 error.
        # search_precision values across the 3 non-error cases: 0.5, 1.0, 0.0
        #   mean = 1.5 / 3 = 0.5
        # task_completed (rate) across the 3 non-error cases: True, False, False
        #   rate = 1/3
        results = [
            _result(
                "c1", CaseStatus.PASS, {"search_precision": 0.5, "task_completed": True}
            ),
            _result(
                "c2",
                CaseStatus.FAIL,
                {"search_precision": 1.0, "task_completed": False},
            ),
            _result(
                "c3",
                CaseStatus.FAIL,
                {"search_precision": 0.0, "task_completed": False},
            ),
            _result("c4", CaseStatus.ERROR, error_detail="boom"),
        ]
        specs = [
            MetricSpec(name="search_precision", kind=AggregationKind.MEAN, gated=False),
            MetricSpec(name="task_completed", kind=AggregationKind.RATE, gated=True),
        ]

        report = aggregate(
            project="demo",
            config_version=1,
            results=results,
            metric_specs=specs,
            run_timestamp=FIXED_TIME,
        )

        assert report.total_cases == 4
        assert report.pass_count == 1
        assert report.fail_count == 2
        assert report.error_count == 1
        assert report.pass_rate == pytest.approx(
            0.25
        )  # 1/4, error counts in denominator

        assert report.metrics["search_precision"].value == pytest.approx(0.5)
        assert report.metrics["search_precision"].gated is False
        assert report.metrics["task_completed"].value == pytest.approx(1 / 3)
        assert report.metrics["task_completed"].gated is True

    def test_median_aggregation(self) -> None:
        results = [
            _result("c1", metrics={"score": 1.0}),
            _result("c2", metrics={"score": 5.0}),
            _result("c3", metrics={"score": 100.0}),
        ]
        specs = [MetricSpec(name="score", kind=AggregationKind.MEDIAN, gated=False)]
        report = aggregate("demo", 1, results, specs, run_timestamp=FIXED_TIME)
        assert report.metrics["score"].value == pytest.approx(5.0)  # median, not mean


class TestEdgeCases:
    """Explicitly required by Phases.md Phase 0 DoD."""

    def test_empty_result_set_raises(self) -> None:
        with pytest.raises(EmptyResultSetError):
            aggregate("demo", 1, results=[], metric_specs=[])

    def test_all_error_run(self) -> None:
        results = [
            _result("c1", CaseStatus.ERROR, error_detail="boom1"),
            _result("c2", CaseStatus.ERROR, error_detail="boom2"),
        ]
        specs = [
            MetricSpec(name="task_completed", kind=AggregationKind.RATE, gated=True)
        ]
        report = aggregate("demo", 1, results, specs, run_timestamp=FIXED_TIME)

        assert report.total_cases == 2
        assert report.pass_count == 0
        assert report.fail_count == 0
        assert report.error_count == 2
        assert report.pass_rate == 0.0
        # No result reported the metric (all errored) -> it must not
        # appear in the report at all, rather than fabricating a 0.0.
        assert "task_completed" not in report.metrics

    def test_single_case_run(self) -> None:
        results = [_result("c1", CaseStatus.PASS, {"task_completed": True})]
        specs = [
            MetricSpec(name="task_completed", kind=AggregationKind.RATE, gated=True)
        ]
        report = aggregate("demo", 1, results, specs, run_timestamp=FIXED_TIME)

        assert report.total_cases == 1
        assert report.pass_count == 1
        assert report.pass_rate == 1.0
        assert report.metrics["task_completed"].value == 1.0

    def test_errored_cases_excluded_from_metric_values_not_counted_as_false(
        self,
    ) -> None:
        """An errored case must not silently count as task_completed=False
        (Rules.md §5) — it must be excluded from the metric computation
        entirely, not folded in as a failure."""
        results = [
            _result("c1", CaseStatus.PASS, {"task_completed": True}),
            _result("c2", CaseStatus.ERROR, error_detail="boom"),
        ]
        specs = [
            MetricSpec(name="task_completed", kind=AggregationKind.RATE, gated=True)
        ]
        report = aggregate("demo", 1, results, specs, run_timestamp=FIXED_TIME)

        # If the errored case were wrongly counted as a 0, rate would be 0.5.
        # Correct behavior: only c1 contributes a value -> rate is 1.0.
        assert report.metrics["task_completed"].value == 1.0

    def test_metric_not_reported_by_any_case_is_omitted_not_fabricated(self) -> None:
        results = [_result("c1", CaseStatus.PASS, metrics={})]
        specs = [
            MetricSpec(name="never_reported", kind=AggregationKind.MEAN, gated=False)
        ]
        report = aggregate("demo", 1, results, specs, run_timestamp=FIXED_TIME)
        assert "never_reported" not in report.metrics
