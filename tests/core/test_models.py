"""Tests for core data models — in particular the guards that enforce
Architecture.md §2's "Scorers are dumb" constraint at the type level.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from eval_pipeline.core.models import (
    CaseStatus,
    EvalConfig,
    RawResult,
    TestCase,
)


def _case(case_id: str = "case-1") -> TestCase:
    return TestCase(id=case_id, input={"x": 1}, golden={"y": 2})


class TestRawResultPreAggregationGuard:
    """RawResult.metrics must reject field names that look like a Scorer
    tried to compute its own aggregate statistic. This is the type-level
    enforcement of Architecture.md's #1 design principle."""

    @pytest.mark.parametrize(
        "bad_field_name",
        [
            "mean_precision",
            "MEAN_precision",
            "median_recall",
            "task_completion_rate",
            "pass_rate",
            "avg_score",
            "aggregate_score",
            "total_passes",
        ],
    )
    def test_rejects_pre_aggregated_looking_field_names(
        self, bad_field_name: str
    ) -> None:
        with pytest.raises(ValidationError, match="pre-aggregated"):
            RawResult(
                case_id="case-1",
                status=CaseStatus.PASS,
                metrics={bad_field_name: 0.5},
            )

    @pytest.mark.parametrize(
        "good_field_name",
        [
            "task_completed",
            "search_precision",
            "search_recall",
            "loop_failed",
        ],
    )
    def test_accepts_raw_per_case_field_names(self, good_field_name: str) -> None:
        # Should not raise.
        result = RawResult(
            case_id="case-1",
            status=CaseStatus.PASS,
            metrics={good_field_name: True},
        )
        assert good_field_name in result.metrics


class TestRawResultErrorStatusConsistency:
    """Rules.md §5: error and fail must never be conflated. An ERROR
    result must always carry an explanation; a non-ERROR result must
    never carry one (that would be confusing about what actually
    happened)."""

    def test_error_status_requires_error_detail(self) -> None:
        with pytest.raises(ValidationError, match="error_detail must be set"):
            RawResult(case_id="case-1", status=CaseStatus.ERROR, error_detail=None)

    def test_error_status_with_detail_is_valid(self) -> None:
        result = RawResult(
            case_id="case-1",
            status=CaseStatus.ERROR,
            error_detail="boom",
        )
        assert result.error_detail == "boom"

    @pytest.mark.parametrize("status", [CaseStatus.PASS, CaseStatus.FAIL])
    def test_non_error_status_rejects_error_detail(self, status: CaseStatus) -> None:
        with pytest.raises(ValidationError, match="only be set when status is ERROR"):
            RawResult(
                case_id="case-1", status=status, error_detail="should not be here"
            )

    @pytest.mark.parametrize("status", [CaseStatus.PASS, CaseStatus.FAIL])
    def test_non_error_status_without_detail_is_valid(self, status: CaseStatus) -> None:
        result = RawResult(case_id="case-1", status=status)
        assert result.error_detail is None


class TestEvalConfigDuplicateCaseIds:
    def test_rejects_duplicate_case_ids(self) -> None:
        with pytest.raises(ValidationError, match="Duplicate test case id"):
            EvalConfig(
                config_version=1,
                project="demo",
                scorer="demo.eval:DemoScorer",
                cases=[_case("dup"), _case("dup")],
            )

    def test_accepts_unique_case_ids(self) -> None:
        config = EvalConfig(
            config_version=1,
            project="demo",
            scorer="demo.eval:DemoScorer",
            cases=[_case("a"), _case("b")],
        )
        assert len(config.cases) == 2

    def test_rejects_empty_case_list(self) -> None:
        with pytest.raises(ValidationError):
            EvalConfig(
                config_version=1,
                project="demo",
                scorer="demo.eval:DemoScorer",
                cases=[],
            )


class TestEvalConfigScorerPath:
    """The scorer path is how a project registers its Scorer (PRD §8
    step 3). A malformed one must fail at validation, not at import time
    deep inside a run."""

    @pytest.mark.parametrize(
        "bad_path",
        [
            "no_colon_at_all",
            ":MissingModule",
            "missing_class:",
            "   :   ",
        ],
    )
    def test_rejects_malformed_import_paths(self, bad_path: str) -> None:
        with pytest.raises(ValidationError, match="pkg.module:ClassName"):
            EvalConfig(
                config_version=1,
                project="demo",
                scorer=bad_path,
                cases=[_case("a")],
            )

    @pytest.mark.parametrize(
        "good_path",
        [
            "eval_pipeline.scorers.example:ExampleScorer",
            "mypkg.sub.mod:Scorer",
            "flat_module:C",
        ],
    )
    def test_accepts_well_formed_import_paths(self, good_path: str) -> None:
        config = EvalConfig(
            config_version=1,
            project="demo",
            scorer=good_path,
            cases=[_case("a")],
        )
        assert config.scorer == good_path
