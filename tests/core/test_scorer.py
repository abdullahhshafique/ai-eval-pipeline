"""Tests for the Scorer ABC's safety wrapper (run_case()).

The whole point of run_case() is that a badly-behaved subclass still
can't crash the run or corrupt results. These tests deliberately
implement "badly-behaved" subclasses to prove the wrapper catches them.
"""

from __future__ import annotations

import pytest

from eval_pipeline.core.models import (
    AggregationKind,
    CaseStatus,
    MetricSpec,
    RawResult,
    TestCase,
)
from eval_pipeline.core.scorer import Scorer


def _case(case_id: str = "case-1") -> TestCase:
    return TestCase(id=case_id, input={}, golden={})


class _SpecsMixin:
    """Supplies the metric_specs the ABC requires, so each fixture below
    only has to express the one score_case() behavior it's testing."""

    @property
    def metric_specs(self) -> list[MetricSpec]:
        return [MetricSpec(name="ok", kind=AggregationKind.RATE, gated=False)]


class WellBehavedScorer(_SpecsMixin, Scorer):
    """A Scorer that does exactly what's expected."""

    def score_case(self, case: TestCase) -> RawResult:
        return RawResult(case_id=case.id, status=CaseStatus.PASS, metrics={"ok": True})


class RaisingScorer(_SpecsMixin, Scorer):
    """A Scorer that forgets to catch its own exception entirely."""

    def score_case(self, case: TestCase) -> RawResult:
        raise RuntimeError("simulated failure deep inside scoring logic")


class WrongCaseIdScorer(_SpecsMixin, Scorer):
    """A Scorer with a bug that returns a result for the wrong case."""

    def score_case(self, case: TestCase) -> RawResult:
        return RawResult(case_id="some-other-case", status=CaseStatus.PASS)


class NoMetricSpecsScorer(Scorer):
    """A Scorer that implements score_case() but forgets metric_specs."""

    def score_case(self, case: TestCase) -> RawResult:
        return RawResult(case_id=case.id, status=CaseStatus.PASS)


def test_scorer_without_metric_specs_cannot_be_instantiated() -> None:
    """metric_specs is abstract deliberately (Rules.md §5, fail loud): a
    Scorer declaring no metrics would produce a report with no numbers,
    so this must fail at construction rather than at report time."""
    with pytest.raises(TypeError, match="metric_specs"):
        NoMetricSpecsScorer()  # type: ignore[abstract]


def test_well_behaved_scorer_passes_through_unchanged() -> None:
    scorer = WellBehavedScorer()
    result = scorer.run_case(_case("case-1"))
    assert result.case_id == "case-1"
    assert result.status == CaseStatus.PASS
    assert result.metrics == {"ok": True}


def test_uncaught_exception_becomes_error_result_not_a_crash() -> None:
    scorer = RaisingScorer()
    # This must NOT raise — that's the entire contract of run_case().
    result = scorer.run_case(_case("case-1"))
    assert result.case_id == "case-1"
    assert result.status == CaseStatus.ERROR
    assert result.error_detail is not None
    assert "RuntimeError" in result.error_detail
    assert "simulated failure" in result.error_detail


def test_mismatched_case_id_is_caught_and_converted_to_error() -> None:
    scorer = WrongCaseIdScorer()
    result = scorer.run_case(_case("case-1"))
    assert result.case_id == "case-1"  # corrected to the case that was actually run
    assert result.status == CaseStatus.ERROR
    assert result.error_detail is not None
    assert "case-1" in result.error_detail
    assert "some-other-case" in result.error_detail
