"""CodingAgentScorer: proves the harness contract on Project 1 (Phase 2).

This Scorer reproduces coding-agent's original Phase 3 evaluation — the
16-issue, 4-metric scorecard published in that project's
docs/phase3_evaluation.md — through the harness's central Aggregator.

Two scoring modes, controlled per-call:

- **Deterministic replay (default, what CI and the regression test use).**
  Each case's outcome is read from the frozen `golden` block in
  configs/coding_agent/eval_config.yaml (orig_status, orig_files_found,
  orig_patch_correct), and this Scorer computes per-case metrics from
  those raw values. It does NOT pre-aggregate — the mean/rate are computed
  centrally. This mode exists because the original task-completion metric
  was a manual judgment and the agent reads the live GitHub HEAD, so a
  fresh re-run today cannot reproduce the published numbers.

- **Live re-run (opt-in, via the constructor flag `live=True`).**
  Invokes the real `coding_agent.orchestrator.AgentOrchestrator` on the
  case's issue text and scores the fresh run. Numbers WILL differ from the
  original scorecard — that is expected and honest, not a regression in
  the harness. This path is for measuring the agent as it is today, and is
  exercised by tests only with mocks (Rules.md §7 never mocks the
  Aggregator's math, but the agent-under-test is exactly the external I/O
  our mocking policy permits faking).

Metric mapping (the 4 original metrics, preserved exactly):

    CodingAgentScorer raw metric   original Phase 3 quantity
    ---------------------------   --------------------------------------
    task_completed  (bool)   ->   task completion rate  (RATE, gated)
    search_precision (float) ->   search precision      (MEAN)
    search_recall    (float) ->   search recall         (MEAN)
    loop_failed     (bool)   ->   loop failure rate     (RATE, gated)

Field names avoid the Aggregator's pre-aggregation guard (e.g.
`loop_failed` not `loop_failure_rate`); the rate is derived centrally.
"""

from __future__ import annotations

from eval_pipeline.core.models import (
    AggregationKind,
    CaseStatus,
    MetricSpec,
    RawResult,
    TestCase,
)
from eval_pipeline.core.scorer import Scorer

# The published Phase 3 numbers this Scorer exists to reproduce exactly.
# Kept here (not just in the test) so the contract is stated next to the
# code that must honor it.
ORIGINAL_TASK_COMPLETION_RATE = 0.0625  # 1/16
ORIGINAL_AVG_PRECISION = 0.13020833333333334
ORIGINAL_AVG_RECALL = 0.34375
ORIGINAL_LOOP_FAILURE_RATE = 0.0  # 0/16


def _precision_recall(expected: list[str], found: list[str]) -> tuple[float, float]:
    """Per-case set precision/recall over repo-relative file paths.

    This is a verbatim re-implementation of the original formula in
    coding_agent/evaluator.py (compute_metrics): TP = |expected ∩ found|;
    precision = TP/|found| (0 when found is empty); recall = TP/|expected|
    (0 when expected is empty). Keeping the float math identical is what
    lets the Aggregator reproduce the original numbers exactly.
    """
    expected_set = set(expected)
    found_set = set(found)
    true_positives = len(expected_set & found_set)
    precision = true_positives / len(found_set) if found_set else 0.0
    recall = true_positives / len(expected_set) if expected_set else 0.0
    return precision, recall


class CodingAgentScorer(Scorer):
    """Score coding-agent's 16-issue suite (replay or live).

    Args:
        live: when False (default), replay the frozen original outcomes
            from each case's `golden` block. When True, invoke the real
            agent (requires the coding_agent package to be importable and
            the GitHub/LLM credentials it needs) and score the fresh run.
    """

    def __init__(self, *, live: bool = False) -> None:
        self.live = live

    @property
    def metric_specs(self) -> list[MetricSpec]:
        # Gating decision (PRD §10 open question): task_completed and
        # loop_failed gate CI; the two search metrics are informational.
        # This mirrors the gated flags in Architecture.md §4's example
        # AggregateReport and is the only place it is decided.
        return [
            MetricSpec(name="task_completed", kind=AggregationKind.RATE, gated=True),
            MetricSpec(name="search_precision", kind=AggregationKind.MEAN, gated=False),
            MetricSpec(name="search_recall", kind=AggregationKind.MEAN, gated=False),
            MetricSpec(name="loop_failed", kind=AggregationKind.RATE, gated=True),
        ]

    def score_case(self, case: TestCase) -> RawResult:
        if self.live:
            return self._score_live(case)
        return self._score_replay(case)

    # -- Deterministic replay -------------------------------------------

    def _score_replay(self, case: TestCase) -> RawResult:
        golden = case.golden
        expected_files = golden["expected_files"]
        found_files = golden["orig_files_found"]
        orig_status = golden["orig_status"]
        patch_correct = golden["orig_patch_correct"]  # None | bool

        try:
            precision, recall = _precision_recall(expected_files, found_files)
        except Exception as exc:  # noqa: BLE001 - surface as ERROR, not crash
            return RawResult(
                case_id=case.id,
                status=CaseStatus.ERROR,
                error_detail=f"could not score replay case: {exc}",
            )

        # Status: the original run's terminal status maps onto the harness's
        # pass/fail/error (never conflating error with fail, Rules.md §5).
        if orig_status == "error":
            return RawResult(
                case_id=case.id,
                status=CaseStatus.ERROR,
                error_detail=str(golden.get("orig_reason", "agent error")),
            )

        # A case "passes" the harness only if the original run produced a
        # manually-verified-correct patch.
        passed = patch_correct is True
        return RawResult(
            case_id=case.id,
            status=CaseStatus.PASS if passed else CaseStatus.FAIL,
            metrics={
                "task_completed": patch_correct is True,
                "search_precision": precision,
                "search_recall": recall,
                "loop_failed": False,
            },
            raw_output={
                "orig_status": orig_status,
                "orig_files_found": found_files,
                "orig_patch_correct": patch_correct,
                "repo": case.input.get("repo"),
                "issue_number": case.input.get("issue_number"),
            },
        )

    # -- Live re-run ------------------------------------------------------

    def _score_live(self, case: TestCase) -> RawResult:
        """Invoke the real coding-agent on this case's issue and score it.

        Imported lazily so the deterministic replay path has no dependency
        on the coding_agent package being installed.
        """
        try:
            # coding_agent is an optional, user-supplied dependency: live mode
            # only. It has no stubs here, so mypy can't verify these names.
            from coding_agent.models import RunRequest  # type: ignore[import-not-found]
            from coding_agent.orchestrator import (  # type: ignore[import-not-found]
                AgentOrchestrator,
            )
        except ImportError as exc:
            return RawResult(
                case_id=case.id,
                status=CaseStatus.ERROR,
                error_detail=(
                    "live mode requires the coding_agent package, which is "
                    f"not importable: {exc}"
                ),
            )

        try:
            orch = AgentOrchestrator()
            result = orch.run(
                RunRequest(
                    repo=str(case.input["repo"]),
                    issue_url=f"https://github.com/{case.input['repo']}/issues/{case.input['issue_number']}",
                )
            )
            found = self._files_found_from_trace(result.trace_path)
        except Exception as exc:  # noqa: BLE001 - agent-under-test failure is ERROR
            return RawResult(
                case_id=case.id,
                status=CaseStatus.ERROR,
                error_detail=f"live coding-agent run failed: {exc}",
            )

        expected_files = case.golden["expected_files"]
        precision, recall = _precision_recall(expected_files, found)

        # Live task completion cannot be auto-derived (the original was a
        # manual judgment). report task_completed=False in live mode and
        # surface the patch path so a human can review it.
        agent_status = result.status
        if agent_status == "error":
            return RawResult(
                case_id=case.id,
                status=CaseStatus.ERROR,
                error_detail=f"agent reported error: {result.reason}",
            )
        return RawResult(
            case_id=case.id,
            status=CaseStatus.FAIL,  # live runs are never auto-PASS
            metrics={
                "task_completed": False,
                "search_precision": precision,
                "search_recall": recall,
                "loop_failed": False,
            },
            raw_output={
                "live_status": agent_status,
                "patch_path": result.patch_path,
                "note": "task_completed not auto-derivable in live mode; "
                "review patch_path manually.",
            },
        )

    @staticmethod
    def _files_found_from_trace(trace_path: str) -> list[str]:
        """Pull repo-relative file paths the agent read, from its trace JSON.

        Mirrors run_evaluation.py's _found_files: every GitHub call whose
        endpoint contains '/contents/' contributes its path suffix.
        """
        import json

        with open(trace_path, encoding="utf-8") as handle:
            trace = json.load(handle)
        files: list[str] = []
        for record in trace.get("records", []):
            if record.get("tool_name") != "github":
                continue
            endpoint = (record.get("input") or {}).get("endpoint", "")
            if "/contents/" in endpoint:
                path = endpoint.split("/contents/", 1)[1]
                if path not in files:
                    files.append(path)
        return files
