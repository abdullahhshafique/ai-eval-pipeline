"""Integration test for the Phase 0 path: Config -> Scorer -> Aggregator.

Architecture.md §11 calls for "a fake/mock Scorer exercising the full
Harness Core -> Aggregator -> Report Writer path end-to-end." The
Harness Core (orchestrating a full run from the CLI) and the Report
Writer are Phase 1 work, not yet built. This test exercises everything
Phase 0 actually owns: loading a real config, running a fake Scorer
against every case in it through the real (unmodified) Scorer.run_case()
wrapper, and feeding the real results into the real Aggregator — proving
the three Phase 0 pieces correctly compose before Phase 1 wires a CLI
on top of them.
"""

from __future__ import annotations

from pathlib import Path

from eval_pipeline.core.aggregator import aggregate
from eval_pipeline.core.config_loader import load_config
from eval_pipeline.core.models import (
    AggregationKind,
    CaseStatus,
    MetricSpec,
    RawResult,
    TestCase,
)
from eval_pipeline.core.scorer import Scorer

FIXTURE_YAML = """
config_version: 1
project: fixture-project
scorer: tests.core.test_phase0_integration:FixtureScorer
cases:
  - id: solvable-case
    input:
      expression: "2 + 2"
    golden:
      answer: 4
  - id: unsolvable-case
    input:
      expression: "10 / 0"
    golden:
      answer: null
  - id: scorer-explodes-on-this-one
    input:
      expression: "trigger-crash"
    golden:
      answer: 0
"""


class FixtureScorer(Scorer):
    """A minimal fake Scorer standing in for a real project's Scorer,
    for exactly one purpose: proving the Scorer -> Aggregator pipeline
    composes correctly end-to-end without needing a real agent to test
    against yet."""

    @property
    def metric_specs(self) -> list[MetricSpec]:
        return [
            MetricSpec(name="task_completed", kind=AggregationKind.RATE, gated=True),
            MetricSpec(name="search_precision", kind=AggregationKind.MEAN, gated=False),
        ]

    def score_case(self, case: TestCase) -> RawResult:
        expression = case.input["expression"]

        if expression == "trigger-crash":
            # Deliberately raise uncaught, to prove Scorer.run_case()'s
            # safety wrapper (not this class's own try/except) is what
            # converts this into a valid ERROR result in the full run.
            raise RuntimeError("simulated agent-under-test crash")

        if expression == "2 + 2":
            return RawResult(
                case_id=case.id,
                status=CaseStatus.PASS,
                metrics={"task_completed": True, "search_precision": 1.0},
            )

        # "10 / 0" - the fixture agent "attempted" the task but got it wrong.
        return RawResult(
            case_id=case.id,
            status=CaseStatus.FAIL,
            metrics={"task_completed": False, "search_precision": 0.0},
        )


def test_full_phase_0_path_config_to_scorer_to_aggregator(tmp_path: Path) -> None:
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text(FIXTURE_YAML, encoding="utf-8")

    # 1. Config Loader: real load_config(), not hand-constructed EvalConfig.
    config = load_config(config_path)
    assert config.project == "fixture-project"
    assert len(config.cases) == 3

    # 2. Scorer: run every case through the REAL Scorer.run_case() wrapper
    #    (not score_case() directly) so the safety-catch behavior is
    #    exercised as it would be in a real run.
    scorer = FixtureScorer()
    results = [scorer.run_case(case) for case in config.cases]

    by_id = {r.case_id: r for r in results}
    assert by_id["solvable-case"].status == CaseStatus.PASS
    assert by_id["unsolvable-case"].status == CaseStatus.FAIL
    # The crash must have been caught by run_case() and converted to a
    # correct ERROR result, not propagated as an exception that would
    # have crashed this whole test.
    assert by_id["scorer-explodes-on-this-one"].status == CaseStatus.ERROR
    assert by_id["scorer-explodes-on-this-one"].error_detail is not None
    assert (
        "simulated agent-under-test crash"
        in by_id["scorer-explodes-on-this-one"].error_detail
    )

    # 3. Aggregator: real aggregate(), fed the real results from step 2 and
    #    the Scorer's OWN declared specs — not a hand-built list — since
    #    that's the path the Harness Core actually takes.
    report = aggregate(
        project=config.project,
        config_version=config.config_version,
        results=results,
        metric_specs=scorer.metric_specs,
    )

    assert report.total_cases == 3
    assert report.pass_count == 1
    assert report.fail_count == 1
    assert report.error_count == 1
    # Errored case excluded from the metric's contributing values -> rate
    # is computed over the 2 non-error cases only: 1 True, 1 False -> 0.5.
    assert report.metrics["task_completed"].value == 0.5
    assert report.metrics["search_precision"].value == 0.5
