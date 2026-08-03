"""CI Regression Gate: compare a new run's gated metrics against a baseline.

This is the ONLY component allowed to turn scores into a pass/fail signal,
and it runs only in CI mode (`evalctl run --ci`) — never for a local run
(Rules.md §13: CI-only gating, CLI is observational).

Decision rules (Phases.md Phase 3, PRD §6):

- Only metrics whose aggregate is `gated=True` can fail the build; the rest
  are reported but ignored for the verdict.
- A metric regresses when it moved in its WORSE direction by more than its
  allowed threshold. Direction comes from MetricAggregate.direction (set on
  the MetricSpec), not from the metric's name — so `loop_failed` (a
  failure rate, LOWER_BETTER) is compared inverted to `search_precision`
  (HIGHER_BETTER) without any name-sniffing.
- Thresholds are per-metric, default 0.0 (any movement in the wrong
  direction fails). Deterministic Scorers (like the coding-agent replay)
  keep 0.0; a flaky LLM-backed Scorer can raise it to absorb run-to-run
  variance without disabling the gate (PRD §10).
- A first-ever CI run has no baseline: it passes by default, and the caller
  (the CLI) stores the run as the new baseline (Phases.md Phase 3).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from eval_pipeline.core.models import (
    AggregateReport,
    MetricDirection,
    RunRecord,
)


class MetricComparison(BaseModel):
    """How one metric changed between baseline and new run."""

    model_config = ConfigDict(frozen=True)

    name: str
    gated: bool
    baseline: float
    new: float
    delta: float  # new - baseline, in raw units
    allowed_drop: float
    regressed: bool


class GateResult(BaseModel):
    """The outcome of a CI regression check."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    first_run: bool  # True when there was no baseline to compare against
    comparisons: list[MetricComparison]

    @property
    def regressions(self) -> list[MetricComparison]:
        """Only the gated metrics that actually regressed."""
        return [c for c in self.comparisons if c.regressed]


def _moved_in_worse_direction(
    direction: MetricDirection, baseline: float, new: float, threshold: float
) -> bool:
    if direction is MetricDirection.LOWER_BETTER:
        # Worse means the value went UP beyond the threshold.
        return new > baseline + threshold
    # HIGHER_BETTER: worse means the value went DOWN beyond the threshold.
    return new < baseline - threshold


def check_regression(
    new: RunRecord,
    baseline: RunRecord | None,
    thresholds: dict[str, float] | None = None,
) -> GateResult:
    """Compare `new`'s gated metrics to `baseline`'s.

    Args:
        new: the run just produced.
        baseline: the stored run to compare against, or None if this is the
            first-ever CI run for the project.
        thresholds: per-metric maximum allowed movement in the worse
            direction before it counts as a regression. Missing metrics use
            0.0. Only applied to gated metrics.

    Returns:
        A GateResult. `passed` is True when there is no baseline (first run)
        or when no gated metric regressed beyond its threshold.
    """
    allowances = thresholds or {}
    new_report: AggregateReport = new.aggregate

    if baseline is None:
        return GateResult(passed=True, first_run=True, comparisons=[])

    base_metrics = baseline.aggregate.metrics
    comparisons: list[MetricComparison] = []
    for name, new_agg in sorted(new_report.metrics.items()):
        base_agg = base_metrics.get(name)
        if base_agg is None:
            # Metric is new in this run — nothing to compare; not a failure.
            continue
        allowed = allowances.get(name, 0.0)
        regressed = new_agg.gated and _moved_in_worse_direction(
            new_agg.direction, base_agg.value, new_agg.value, allowed
        )
        comparisons.append(
            MetricComparison(
                name=name,
                gated=new_agg.gated,
                baseline=base_agg.value,
                new=new_agg.value,
                delta=new_agg.value - base_agg.value,
                allowed_drop=allowed,
                regressed=regressed,
            )
        )

    passed = not any(c.regressed for c in comparisons)
    return GateResult(passed=passed, first_run=False, comparisons=comparisons)


def format_gate_summary(result: GateResult, project: str) -> str:
    """Render the gate outcome as human-readable text for CI logs."""
    if result.first_run:
        return (
            f"CI regression gate: no baseline for {project!r} yet — this run "
            "passes by default and becomes the new baseline."
        )
    lines = [
        f"CI regression gate for {project!r}: " + ("PASS" if result.passed else "FAIL")
    ]
    for c in result.comparisons:
        direction_word = "regressed" if c.regressed else "ok"
        gated = " [gated]" if c.gated else ""
        meta = f"(Δ {c.delta:+.4f}, allowed drop {c.allowed_drop:.4f}){gated}"
        lines.append(
            f"  {c.name}: {c.baseline:.4f} -> {c.new:.4f} {meta} {direction_word}"
        )
    return "\n".join(lines)
