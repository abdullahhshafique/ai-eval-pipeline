"""Tests for the Harness Core (harness.run_project) and Scorer resolution.

These exercise the Phase 1 critical path (Architecture.md §6): load a
config, resolve the Scorer named by it, run every case through the real
run_case() wrapper, and aggregate into a RunRecord. They mock nothing in
the harness itself — only the outermost agent-under-test, which here is
just a fake Scorer.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from eval_pipeline.core.aggregator import EmptyResultSetError
from eval_pipeline.core.config_loader import ConfigError
from eval_pipeline.core.harness import UnknownCaseError, run_project
from eval_pipeline.core.models import (
    AggregationKind,
    CaseStatus,
    MetricSpec,
    RawResult,
    TestCase,
)
from eval_pipeline.core.registry import ScorerResolutionError, resolve_scorer
from eval_pipeline.core.scorer import Scorer


class _EchoScorer(Scorer):
    """A Scorer that passes cases whose golden.answer is truthy and
    errors on a case whose id contains 'explode'. Deterministic, no I/O."""

    @property
    def metric_specs(self) -> list[MetricSpec]:
        return [
            MetricSpec(name="task_completed", kind=AggregationKind.RATE, gated=True),
            MetricSpec(name="score", kind=AggregationKind.MEAN, gated=False),
        ]

    def score_case(self, case: TestCase) -> RawResult:
        if "explode" in case.id:
            raise RuntimeError("boom from _EchoScorer")
        ok = bool(case.golden.get("answer"))
        return RawResult(
            case_id=case.id,
            status=CaseStatus.PASS if ok else CaseStatus.FAIL,
            metrics={"task_completed": ok, "score": 1.0 if ok else 0.0},
        )


_CONFIG_YAML = """
config_version: 1
project: harness-demo
scorer: "tests.core.test_harness:_EchoScorer"
cases:
  - id: good-case
    input: {}
    golden: {answer: true}
  - id: bad-case
    input: {}
    golden: {answer: false}
  - id: explode-case
    input: {}
    golden: {answer: false}
"""


def _write_config(tmp_path: Path, body: str = _CONFIG_YAML) -> Path:
    path = tmp_path / "eval_config.yaml"
    path.write_text(body, encoding="utf-8")
    return path


class TestRunProjectHappyPath:
    def test_full_run_returns_record_with_correct_aggregate(
        self, tmp_path: Path
    ) -> None:
        config = _write_config(tmp_path)
        record = run_project(config)

        agg = record.aggregate
        assert agg.project == "harness-demo"
        assert agg.config_version == 1
        assert agg.total_cases == 3
        assert agg.pass_count == 1
        assert agg.fail_count == 1
        assert agg.error_count == 1  # explode-case caught by run_case wrapper
        assert len(record.results) == 3

        # task_completed rate over the two non-error cases: 1/2.
        assert agg.metrics["task_completed"].value == pytest.approx(0.5)
        assert agg.metrics["score"].kind == AggregationKind.MEAN

    def test_single_case_run(self, tmp_path: Path) -> None:
        config = _write_config(tmp_path)
        record = run_project(config, case_id="good-case")
        assert record.aggregate.total_cases == 1
        assert record.aggregate.pass_count == 1

    def test_unknown_case_id_raises_with_available_ids(self, tmp_path: Path) -> None:
        config = _write_config(tmp_path)
        with pytest.raises(UnknownCaseError, match="good-case"):
            run_project(config, case_id="nope")

    def test_missing_config_raises_config_error(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError):
            run_project(tmp_path / "does_not_exist.yaml")


class TestResolveScorer:
    def test_resolves_valid_path(self) -> None:
        scorer = resolve_scorer("tests.core.test_harness:_EchoScorer")
        assert isinstance(scorer, _EchoScorer)

    @pytest.mark.parametrize(
        "bad_path",
        ["no_colon", "mod:", ":Class", "  :  "],
    )
    def test_malformed_path_rejected(self, bad_path: str) -> None:
        with pytest.raises(ScorerResolutionError, match="Malformed"):
            resolve_scorer(bad_path)

    def test_missing_module(self) -> None:
        with pytest.raises(ScorerResolutionError, match="Could not import"):
            resolve_scorer("no.such.module:Thing")

    def test_missing_attribute(self) -> None:
        with pytest.raises(ScorerResolutionError, match="no attribute"):
            resolve_scorer("tests.core.test_harness:DoesNotExist")

    def test_non_class_target(self) -> None:
        with pytest.raises(ScorerResolutionError, match="not a class"):
            # _CONFIG_YAML is a module-level string, not a class.
            resolve_scorer("tests.core.test_harness:_CONFIG_YAML")

    def test_non_scorer_subclass(self) -> None:
        with pytest.raises(ScorerResolutionError, match="subclass"):
            # Path is a class, but not a Scorer.
            resolve_scorer("pathlib:Path")


class TestRunProjectScorerErrors:
    def test_config_with_unresolvable_scorer_fails_loud(self, tmp_path: Path) -> None:
        body = """
config_version: 1
project: bad-scorer-demo
scorer: "no.such.module:Thing"
cases:
  - id: c1
    input: {}
    golden: {}
"""
        config = _write_config(tmp_path, body)
        with pytest.raises(ScorerResolutionError):
            run_project(config)


# EmptyResultSetError is enforced by the Aggregator; the harness guard
# (EvalConfig non-empty + UnknownCaseError) makes it unreachable from a
# real config, so we only assert the type exists for documentation.
def test_empty_result_set_error_type_is_importable() -> None:
    assert issubclass(EmptyResultSetError, ValueError)
