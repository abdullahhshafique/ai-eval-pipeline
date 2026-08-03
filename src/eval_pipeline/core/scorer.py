"""The Scorer contract (Architecture.md §5).

Every project (coding-agent, and every project from 3-13 going forward)
implements one subclass of Scorer. A Scorer's only job is to answer
"what happened on this one case" — it must never compute aggregate
statistics (that's the Aggregator's job, see aggregator.py) and it must
never let an exception escape uncaught (Rules.md §5).

A Scorer also declares, via `metric_specs`, how each metric it emits
should be aggregated. That's a declaration of intent, not a computation:
the Scorer says "search_precision is a mean, task_completed is a rate"
and the Aggregator does the arithmetic. This is what lets the Aggregator
stay entirely project-agnostic (Architecture.md §2).

`Scorer.run_case()` is the method the Harness Core actually calls. It is
NOT abstract — it wraps the subclass's `score_case()` in a try/except so
that even a Scorer implementation that forgets to catch its own
exceptions still degrades to a correct RawResult(status=ERROR) instead
of crashing the whole run. This is Architecture.md §10's "the harness
catches it there as a last resort" behavior, implemented as an
unavoidable wrapper rather than a convention a subclass could skip.
"""

from __future__ import annotations

import traceback
from abc import ABC, abstractmethod

from eval_pipeline.core.models import CaseStatus, MetricSpec, RawResult, TestCase


class Scorer(ABC):
    """Base class every project-specific Scorer must subclass.

    Subclasses implement `score_case()` and `metric_specs`. Callers (the
    Harness Core, or tests) call `run_case()`, never `score_case()`
    directly, so the safety wrapper always applies.
    """

    @property
    @abstractmethod
    def metric_specs(self) -> list[MetricSpec]:
        """Declare how each metric this Scorer emits should be aggregated,
        and whether it gates CI.

        PRD §6 puts this on the Scorer deliberately: the harness core has
        no idea whether "search_precision" should be averaged or treated
        as a rate — that's domain knowledge only the project's Scorer
        has. The Aggregator stays project-agnostic by being *told*
        (Architecture.md §2).

        Each `name` must match a key the Scorer actually puts in
        `RawResult.metrics`; a spec naming a metric no case reports is
        omitted from the report rather than fabricated as zero (see
        aggregator._aggregate_one_metric).

        This is abstract rather than defaulting to an empty list on
        purpose — a Scorer that declares no metrics produces a report
        with no numbers in it, which is exactly the silent-uselessness
        Rules.md §5 ("fail loud, never fail silent") exists to prevent.
        """
        raise NotImplementedError

    @abstractmethod
    def score_case(self, case: TestCase) -> RawResult:
        """Score exactly one test case and return a RawResult.

        Implementations SHOULD catch their own exceptions and return
        RawResult(status=CaseStatus.ERROR, error_detail=...) directly —
        that gives a more precise error_detail than the generic one
        run_case() falls back to. But implementations are not required
        to be perfectly defensive: run_case() guarantees that even an
        uncaught exception here becomes a valid ERROR result rather than
        crashing the run.

        Must NOT return metrics that look pre-aggregated (see
        RawResult's field validator in models.py) — this method reports
        on ONE case, never a statistic computed across many.
        """
        raise NotImplementedError

    def run_case(self, case: TestCase) -> RawResult:
        """Entry point the Harness Core calls. Do not override this.

        Wraps score_case() so that a subclass forgetting to catch an
        exception still produces a well-formed ERROR result instead of
        taking down the entire run (Rules.md §5, Architecture.md §10).
        """
        try:
            result = self.score_case(case)
        except Exception as exc:  # noqa: BLE001 - intentional last-resort catch-all
            return RawResult(
                case_id=case.id,
                status=CaseStatus.ERROR,
                error_detail=(
                    f"Unhandled exception in {type(self).__name__}.score_case(): "
                    f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
                ),
            )

        if result.case_id != case.id:
            # Defensive check: a Scorer returning a mismatched case_id is a
            # bug that would silently corrupt the report (results attributed
            # to the wrong case). Fail loud rather than let it pass quietly.
            return RawResult(
                case_id=case.id,
                status=CaseStatus.ERROR,
                error_detail=(
                    f"{type(self).__name__}.score_case() returned a RawResult "
                    f"for case_id={result.case_id!r} but was called for "
                    f"case_id={case.id!r}. This must never happen — check the "
                    "Scorer implementation."
                ),
            )
        return result
