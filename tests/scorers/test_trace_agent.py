"""Tests for TraceAgentScorer — the Phase 4 synthetic second example.

These exist for two reasons. First, ordinary unit coverage of the scoring
math. Second, and more importantly for Phase 4's purpose ("prove the
contract generalizes"): the aggregate test below shows a trace-matching
project flowing through the same run_case -> aggregate pipeline as
coding-agent, with hand-computed expected numbers (Phases.md Phase 0
carried the same hand-calculation requirement; the expectations are
worked out in the demo config's header comments).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from eval_pipeline.core.aggregator import aggregate
from eval_pipeline.core.config_loader import load_config
from eval_pipeline.core.models import CaseStatus, MetricDirection, TestCase
from eval_pipeline.scorers.trace_agent import TraceAgentScorer, _count_inversions

CONFIG_PATH = (
    Path(__file__).resolve().parents[2]
    / "configs"
    / "trace_agent_demo"
    / "eval_config.yaml"
)

EXPECTED = ["search", "plan", "act", "verify", "report"]


def _case(actual: list[str], case_id: str = "t1") -> TestCase:
    return TestCase(
        id=case_id,
        input={"task": "demo"},
        golden={"expected_steps": EXPECTED, "actual_trace": actual},
    )


class TestInversionCounting:
    def test_perfect_order_is_zero(self) -> None:
        assert _count_inversions(EXPECTED, EXPECTED) == 0

    def test_single_adjacent_swap_is_one(self) -> None:
        swapped = ["search", "act", "plan", "verify", "report"]
        assert _count_inversions(EXPECTED, swapped) == 1

    def test_reversed_expected_is_maximally_inverted(self) -> None:
        # All C(5,2) = 10 pairs out of order.
        assert _count_inversions(EXPECTED, list(reversed(EXPECTED))) == 10

    def test_missing_step_counts_against_everything_after_it(self) -> None:
        # "verify" removed: only the (verify, report) pair flips.
        assert _count_inversions(EXPECTED, ["search", "plan", "act", "report"]) == 1

    def test_extra_step_does_not_create_inversion(self) -> None:
        assert _count_inversions(EXPECTED, EXPECTED + ["celebrate"]) == 0


class TestPerCaseScoring:
    def test_exact_trace_passes_with_zeroes(self) -> None:
        result = TraceAgentScorer().run_case(_case(EXPECTED))
        assert result.status == CaseStatus.PASS
        assert result.metrics == {
            "steps_exact": True,
            "order_inversions": 0,
            "extra_steps": 0,
        }

    def test_malformed_golden_is_error_not_crash(self) -> None:
        bad = TestCase(id="bad", input={}, golden={"expected_steps": EXPECTED})
        result = TraceAgentScorer().run_case(bad)
        assert result.status == CaseStatus.ERROR
        assert result.error_detail is not None

    def test_metric_specs_declare_lower_better_for_inversions(self) -> None:
        specs = {spec.name: spec for spec in TraceAgentScorer().metric_specs}
        assert specs["order_inversions"].direction is MetricDirection.LOWER_BETTER
        assert specs["steps_exact"].gated is True
        assert specs["extra_steps"].gated is False


class TestConfigAndAggregates:
    """Drives the real demo config through the real Aggregator and asserts
    the hand-computed numbers from the config header."""

    def test_hand_calculated_aggregates(self) -> None:
        config = load_config(CONFIG_PATH)
        scorer = TraceAgentScorer()
        results = [scorer.run_case(c) for c in config.cases]

        report = aggregate(
            project=config.project,
            config_version=config.config_version,
            results=results,
            metric_specs=scorer.metric_specs,
        )

        assert report.total_cases == 4
        assert report.pass_count == 1
        assert report.fail_count == 3
        assert report.error_count == 0
        assert report.pass_rate == pytest.approx(0.25)

        assert report.metrics["steps_exact"].value == pytest.approx(0.25)
        assert report.metrics["steps_exact"].gated is True
        # Per-case inversions are 0 (exact) + 2 (act,verify both before plan)
        # + 1 (missing verify flips vs report) + 1 (act/plan swap) = 4; 4/4 = 1.0.
        assert report.metrics["order_inversions"].value == pytest.approx(1.0)
        assert (
            report.metrics["order_inversions"].direction is MetricDirection.LOWER_BETTER
        )
        assert report.metrics["extra_steps"].value == pytest.approx(0.25)

    def test_gate_flags_worse_trace_run(self) -> None:
        # Phase 4 proof that the CI gate works for trace metrics too: a run
        # with MORE inversions than the demo config would be caught as a
        # regression against this baseline.
        from eval_pipeline.ci.regression_gate import check_regression
        from eval_pipeline.core.models import RunRecord

        config = load_config(CONFIG_PATH)
        scorer = TraceAgentScorer()
        baseline_record = RunRecord(
            aggregate=aggregate(
                config.project,
                config.config_version,
                [scorer.run_case(c) for c in config.cases],
                scorer.metric_specs,
            ),
            results=[],
        )
        worse_scorer = TraceAgentScorer()
        worse_cases = [
            _case(list(reversed(EXPECTED)), case_id=c.id) for c in config.cases
        ]
        worse_record = RunRecord(
            aggregate=aggregate(
                config.project,
                config.config_version,
                [worse_scorer.run_case(c) for c in worse_cases],
                worse_scorer.metric_specs,
            ),
            results=[],
        )
        gate = check_regression(worse_record, baseline_record)
        assert gate.passed is False
        assert {c.name for c in gate.regressions} == {
            "steps_exact",
            "order_inversions",
        }
