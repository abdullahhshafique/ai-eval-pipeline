"""CI integration (Phase 3): the regression gate.

`eval_pipeline.ci.regression_gate` is the only component that may turn a
score into a pass/fail signal, and it runs only under `evalctl run --ci`.
Local runs never invoke it (Rules.md §13).
"""

from eval_pipeline.ci.regression_gate import (
    GateResult,
    MetricComparison,
    check_regression,
    format_gate_summary,
)

__all__ = [
    "GateResult",
    "MetricComparison",
    "check_regression",
    "format_gate_summary",
]
