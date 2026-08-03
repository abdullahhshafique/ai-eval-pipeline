"""Tests for the CI regression gate (ci/regression_gate.py).

These pin down the exact gating semantics Phase 3 promises (Phases.md):

- Only gated metrics can fail the build (informational metrics report but
  never gate).
- Direction matters: a LOWER_BETTER metric (failure rate) regresses when it
  goes UP; a HIGHER_BETTER metric regresses when it goes DOWN.
- A first run (no baseline) passes by default.
- Thresholds absorb run-to-run wobble without disabling the gate.
"""

from __future__ import annotations

from datetime import UTC, datetime

from eval_pipeline.ci.regression_gate import (
    check_regression,
    format_gate_summary,
)
from eval_pipeline.core.models import (
    AggregateReport,
    AggregationKind,
    MetricAggregate,
    MetricDirection,
    RunRecord,
)

_TS = datetime(2026, 8, 2, tzinfo=UTC)


def _agg(
    value: float,
    kind: AggregationKind = AggregationKind.MEAN,
    gated: bool = True,
    direction: MetricDirection = MetricDirection.HIGHER_BETTER,
) -> MetricAggregate:
    return MetricAggregate(value=value, kind=kind, gated=gated, direction=direction)


def _record(metrics: dict[str, MetricAggregate]) -> RunRecord:
    report = AggregateReport(
        project="demo",
        run_timestamp=_TS,
        config_version=1,
        total_cases=10,
        pass_count=5,
        fail_count=5,
        error_count=0,
        pass_rate=0.5,
        metrics=metrics,
    )
    return RunRecord(aggregate=report, results=[])


class TestNoBaseline:
    def test_first_run_passes_and_is_flagged(self) -> None:
        new = _record({"a": _agg(0.5)})
        result = check_regression(new, baseline=None)
        assert result.passed is True
        assert result.first_run is True
        assert result.comparisons == []


class TestDirection:
    def test_higher_better_regresses_on_drop(self) -> None:
        base = _record({"precision": _agg(0.30)})
        new = _record({"precision": _agg(0.10)})
        result = check_regression(new, base)
        assert result.passed is False
        assert result.regressions[0].name == "precision"

    def test_higher_better_ok_on_rise(self) -> None:
        base = _record({"precision": _agg(0.30)})
        new = _record({"precision": _agg(0.95)})
        assert check_regression(new, base).passed is True

    def test_lower_better_regresses_on_rise(self) -> None:
        base = _record(
            {
                "loop_failed": _agg(
                    0.0, AggregationKind.RATE, True, MetricDirection.LOWER_BETTER
                )
            }
        )
        new = _record(
            {
                "loop_failed": _agg(
                    1.0 / 10, AggregationKind.RATE, True, MetricDirection.LOWER_BETTER
                )
            }
        )
        result = check_regression(new, base)
        assert result.passed is False
        assert result.regressions[0].name == "loop_failed"

    def test_lower_better_ok_on_drop(self) -> None:
        base = _record(
            {
                "loop_failed": _agg(
                    0.2, AggregationKind.RATE, True, MetricDirection.LOWER_BETTER
                )
            }
        )
        new = _record(
            {
                "loop_failed": _agg(
                    0.0, AggregationKind.RATE, True, MetricDirection.LOWER_BETTER
                )
            }
        )
        assert check_regression(new, base).passed is True


class TestGating:
    def test_informational_metric_does_not_fail(self) -> None:
        base = _record({"notes": _agg(0.9, gated=False)})
        new = _record({"notes": _agg(0.0, gated=False)})  # collapsed entirely
        assert check_regression(new, base).passed is True

    def test_mixed_gated_and_informational(self) -> None:
        base = _record(
            {
                "task_completed": _agg(0.5, AggregationKind.RATE, True),
                "notes": _agg(0.9, gated=False),
            }
        )
        new = _record(
            {
                "task_completed": _agg(0.5, AggregationKind.RATE, True),
                "notes": _agg(0.0, gated=False),
            }
        )
        assert check_regression(new, base).passed is True


class TestThresholds:
    def test_within_threshold_passes(self) -> None:
        base = _record({"precision": _agg(0.30)})
        new = _record({"precision": _agg(0.27)})
        result = check_regression(new, base, thresholds={"precision": 0.05})
        assert result.passed is True

    def test_beyond_threshold_fails(self) -> None:
        base = _record({"precision": _agg(0.30)})
        new = _record({"precision": _agg(0.20)})
        result = check_regression(new, base, thresholds={"precision": 0.05})
        assert result.passed is False


class TestNewMetricInRun:
    def test_metric_absent_from_baseline_is_not_a_failure(self) -> None:
        base = _record({"precision": _agg(0.30)})
        new = _record(
            {
                "precision": _agg(0.30),
                "brand_new": _agg(1.0, AggregationKind.RATE, True),
            }
        )
        result = check_regression(new, base)
        assert result.passed is True
        assert all(c.name != "brand_new" for c in result.comparisons)


class TestFormatSummary:
    def test_first_run_message(self) -> None:
        assert "no baseline" in format_gate_summary(
            check_regression(_record({}), None), "demo"
        )

    def test_fail_message_lists_regressions(self) -> None:
        base = _record(
            {
                "loop_failed": _agg(
                    0.0, AggregationKind.RATE, True, MetricDirection.LOWER_BETTER
                )
            }
        )
        new = _record(
            {
                "loop_failed": _agg(
                    0.25, AggregationKind.RATE, True, MetricDirection.LOWER_BETTER
                )
            }
        )
        text = format_gate_summary(check_regression(new, base), "demo")
        assert "FAIL" in text
        assert "loop_failed" in text
        assert "regressed" in text
