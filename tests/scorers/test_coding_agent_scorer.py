"""Unit tests for CodingAgentScorer, plus the Phase 2 regression test.

The headline test (`test_rescore_reproduces_original_phase3_numbers`) is
the Phase 2 exit criterion: the harness must reproduce coding-agent's four
published Phase 3 numbers EXACTLY (tolerance = 0, the decision recorded in
configs/coding_agent/eval_config.yaml) when fed the frozen per-case data
through the real aggregator. Determinism is achievable because scoring
replays frozen original outcomes rather than re-invoking the agent.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from eval_pipeline.core.aggregator import aggregate
from eval_pipeline.core.config_loader import load_config
from eval_pipeline.core.models import CaseStatus, EvalConfig, RawResult, TestCase
from eval_pipeline.core.scorer import Scorer
from eval_pipeline.scorers.coding_agent import (
    ORIGINAL_AVG_PRECISION,
    ORIGINAL_AVG_RECALL,
    ORIGINAL_LOOP_FAILURE_RATE,
    ORIGINAL_TASK_COMPLETION_RATE,
    CodingAgentScorer,
    _precision_recall,
)

CONFIG_PATH = (
    Path(__file__).resolve().parents[2]
    / "configs"
    / "coding_agent"
    / "eval_config.yaml"
)


def _full_replay_report() -> tuple[EvalConfig, Scorer, list[RawResult]]:
    config = load_config(CONFIG_PATH)
    scorer = CodingAgentScorer()  # deterministic replay
    results = [scorer.run_case(case) for case in config.cases]
    return config, scorer, results


class TestPrecisionRecallFormula:
    """The formula must match the original evaluator.py exactly."""

    def test_basic_sets(self) -> None:
        p, r = _precision_recall(["a", "b"], ["a"])
        assert p == 1.0  # 1 found, 1 correct
        assert r == 0.5  # 1 of 2 expected found

    def test_empty_found_gives_zero_precision(self) -> None:
        p, r = _precision_recall(["a"], [])
        assert p == 0.0
        assert r == 0.0

    def test_empty_expected_gives_zero_recall(self) -> None:
        p, r = _precision_recall([], ["a"])
        assert p == 0.0  # TP=0 over 1 found
        assert r == 0.0  # guard against empty denominator


class TestReplayScoring:
    def test_config_has_16_cases_and_validates(self) -> None:
        config = load_config(CONFIG_PATH)
        assert config.project == "coding-agent"
        assert len(config.cases) == 16
        assert config.scorer == "eval_pipeline.scorers.coding_agent:CodingAgentScorer"

    def test_known_pass_case(self) -> None:
        # click-issue-3458 is the single patch_correct=true case.
        config = load_config(CONFIG_PATH)
        scorer = CodingAgentScorer()
        case = next(c for c in config.cases if c.id == "click-issue-3458")
        result = scorer.run_case(case)
        assert result.status == CaseStatus.PASS
        assert result.metrics["task_completed"] is True
        assert result.metrics["search_precision"] == pytest.approx(0.5)
        assert result.metrics["search_recall"] == pytest.approx(1.0)

    def test_error_status_maps_to_error_not_fail(self) -> None:
        # No orig case is status=error in the frozen data, so synthesize one.
        case = TestCase(
            id="synthetic",
            input={"repo": "r", "issue_number": 1},
            golden={
                "expected_files": ["a.py"],
                "orig_status": "error",
                "orig_files_found": [],
                "orig_patch_correct": None,
                "orig_reason": "budget exhausted",
            },
        )
        result = CodingAgentScorer().run_case(case)
        assert result.status == CaseStatus.ERROR
        assert result.error_detail == "budget exhausted"

    def test_metrics_names_are_raw_not_preaggregated(self) -> None:
        result = CodingAgentScorer().run_case(
            TestCase(
                id="x",
                input={"repo": "r", "issue_number": 1},
                golden={
                    "expected_files": ["a.py"],
                    "orig_status": "insufficient_context",
                    "orig_files_found": ["a.py"],
                    "orig_patch_correct": None,
                },
            )
        )
        # These names must survive RawResult's pre-aggregation guard.
        assert set(result.metrics) == {
            "task_completed",
            "search_precision",
            "search_recall",
            "loop_failed",
        }


class TestRegressionVsOriginalPhase3:
    """The Phase 2 exit criterion (Phases.md). Tolerance is exact (0.0)."""

    def test_rescore_reproduces_original_phase3_numbers(self) -> None:
        config, scorer, results = _full_replay_report()

        report = aggregate(
            project=config.project,
            config_version=config.config_version,
            results=results,
            metric_specs=scorer.metric_specs,
        )

        assert report.total_cases == 16
        assert report.error_count == 0

        # tolerance = 0.0 (exact). See config header for why this is safe.
        assert report.metrics["task_completed"].value == pytest.approx(
            ORIGINAL_TASK_COMPLETION_RATE, abs=0.0
        )
        assert report.metrics["search_precision"].value == pytest.approx(
            ORIGINAL_AVG_PRECISION, abs=0.0
        )
        assert report.metrics["search_recall"].value == pytest.approx(
            ORIGINAL_AVG_RECALL, abs=0.0
        )
        assert report.metrics["loop_failed"].value == pytest.approx(
            ORIGINAL_LOOP_FAILURE_RATE, abs=0.0
        )


class TestLiveMode:
    def test_live_mode_without_coding_agent_package_errors_cleanly(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Simulate the coding_agent package being absent by making its import
        # blow up, regardless of whether it's actually installed here.
        import builtins
        from typing import Any

        real_import = builtins.__import__

        def fake_import(
            name: str,
            globals: dict[str, Any] | None = None,
            locals: dict[str, Any] | None = None,
            fromlist: tuple[str, ...] = (),
            level: int = 0,
        ) -> Any:
            if name.startswith("coding_agent"):
                raise ImportError("no coding_agent here")
            return real_import(name, globals, locals, fromlist, level)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        case = TestCase(
            id="live",
            input={"repo": "pallets/click", "issue_number": 2819},
            golden={"expected_files": ["src/click/core.py"]},
        )
        result = CodingAgentScorer(live=True).run_case(case)
        assert result.status == CaseStatus.ERROR
        assert result.error_detail is not None
        assert "coding_agent" in result.error_detail
