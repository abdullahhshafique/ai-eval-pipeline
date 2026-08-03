"""TraceAgentScorer — a synthetic worked example for Phase 4.

This Scorer exists to prove the harness contract generalizes beyond
diff-matching (Phases.md Phase 4: "a single data point (diff-matching)
doesn't validate that the contract genuinely generalizes"). CodingAgentScorer
scores *files found / patches produced*; this Scorer scores a **multi-step
agent plan-trace** — a completely different output shape — using nothing but
the same TestCase/RawResult contract that coding-agent used.

What it pretends to evaluate: a futures "orchestrator" agent that must emit
a fixed, ordered pipeline of steps (search → plan → act → verify → report)
for each task. The cases in configs/trace_agent_demo/eval_config.yaml carry
the agent's (pre-recorded, synthetic) trace plus the golden expected step
sequence, exactly the way configs/coding_agent carries frozen ground truth.

Per-case metrics it emits (all raw, never pre-aggregated):

- steps_exact (bool): the trace exactly equals the golden step sequence.
- order_inversions (int): ordered pairs of golden steps that appear out of
  order (or with absent steps counted as maximally inverted). This is a
  LOWER_BETTER metric — the harness's only coding-agent metrics were all
  HIGHER_BETTER or bool-rates, so this example also exercises the
  MetricDirection machinery Phase 3 added.
- extra_steps (int): steps in the trace that aren't in the golden sequence
  (verbosity/unexpected-action count). Informational.

It makes zero external calls and keeps zero state: fully deterministic, so a
fresh CI run for this demo project is itself a zero-tolerance gate.
"""

from __future__ import annotations

from itertools import combinations

from eval_pipeline.core.models import (
    AggregationKind,
    CaseStatus,
    MetricDirection,
    MetricSpec,
    RawResult,
    TestCase,
)
from eval_pipeline.core.scorer import Scorer


def _count_inversions(expected: list[str], actual: list[str]) -> int:
    """Ordered (i<j) pairs of expected steps whose actual order is wrong.

    Position lookup uses the FIRST occurrence of each step; a step absent
    from the trace is treated as sitting at position len(actual) (i.e.
    after every present step), which flips it out of order against
    everything the golden says should come after it. This is a plain,
    hand-checkable definition — the worked example for Phase 4's docs.
    """
    first_pos: dict[str, int] = {}
    for idx, step in enumerate(actual):
        first_pos.setdefault(step, idx)
    missing = len(actual)

    def pos(step: str) -> int:
        return first_pos.get(step, missing)

    inversions = 0
    for first, second in combinations(expected, 2):
        if pos(first) >= pos(second):
            inversions += 1
    return inversions


class TraceAgentScorer(Scorer):
    """Score a synthetic multi-step agent trace against its golden sequence."""

    @property
    def metric_specs(self) -> list[MetricSpec]:
        # steps_exact is the primary quality signal (RATE over cases) and is
        # gated; order_inversions is gated too, LOWER_BETTER, because a rise
        # means the agent is losing step discipline; extra_steps is reported
        # for context only.
        return [
            MetricSpec(name="steps_exact", kind=AggregationKind.RATE, gated=True),
            MetricSpec(
                name="order_inversions",
                kind=AggregationKind.MEAN,
                gated=True,
                direction=MetricDirection.LOWER_BETTER,
            ),
            MetricSpec(name="extra_steps", kind=AggregationKind.MEAN, gated=False),
        ]

    def score_case(self, case: TestCase) -> RawResult:
        try:
            expected = case.golden["expected_steps"]
            actual = case.golden["actual_trace"]
        except KeyError as exc:
            # Malformed golden data for this case is a case-level ERROR,
            # never a crash (Rules.md §5).
            return RawResult(
                case_id=case.id,
                status=CaseStatus.ERROR,
                error_detail=f"trace case missing golden field: {exc}",
            )

        inversions = _count_inversions(expected, actual)
        extra = sum(1 for step in actual if step not in expected)
        exact = list(actual) == list(expected)

        return RawResult(
            case_id=case.id,
            status=CaseStatus.PASS if exact else CaseStatus.FAIL,
            metrics={
                "steps_exact": exact,
                "order_inversions": inversions,
                "extra_steps": extra,
            },
            raw_output={
                "expected_steps": expected,
                "actual_trace": actual,
                "inverted_pairs": inversions,
            },
        )
