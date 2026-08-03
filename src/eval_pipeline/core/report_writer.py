"""Report Writer: turns a RunRecord into a JSON file and a human summary.

Architecture.md §3 gives this component two jobs — machine-readable JSON
and a human-readable summary — and they have different audiences:

- The JSON is what CI reads, what the Run History Store persists, and
  what Phase 3's regression gate will diff against a baseline. It has to
  round-trip losslessly back into the model.
- The summary is what a person reads in a terminal. Phase 1's exit
  criterion is that a human can "read and trust [it] without
  cross-checking source code", which is why it names the specific cases
  that failed rather than only printing an aggregate percentage
  (PRD §3, P1).

`format_human_summary()` returns a string instead of printing, so the
CLI owns all I/O and tests can assert on the text directly.
"""

from __future__ import annotations

from pathlib import Path

from eval_pipeline.core.models import CaseStatus, RunRecord

_INDENT = "  "


def write_json_report(record: RunRecord, path: Path) -> None:
    """Serialize a full run to JSON at `path`, creating parent dirs.

    Pydantic handles the datetime -> ISO-8601 and nested-model
    serialization, so the on-disk shape matches Architecture.md §4
    without any hand-built dicts that could drift from the schema.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(indent=2), encoding="utf-8")


def _format_metric_line(name: str, value: float, kind: str, gated: bool) -> str:
    gate_marker = "  [gated]" if gated else ""
    return f"{_INDENT}{name}: {value:.4f} ({kind}){gate_marker}"


def _format_failure_line(case_id: str, status: CaseStatus, detail: str | None) -> str:
    line = f"{_INDENT}[{status.value.upper():<5}] {case_id}"
    if detail:
        # Scorer tracebacks are multi-line; the summary shows only the
        # first line and leaves the full text in the JSON report.
        first_line = detail.strip().splitlines()[0]
        line += f" — {first_line}"
    return line


def format_human_summary(record: RunRecord) -> str:
    """Render a run as human-readable text for the terminal.

    Deliberately reports error_count on its own line, never folded into
    fails: Rules.md §5 requires the two stay visibly distinct, because a
    fail is a signal about the agent under test while an error is a
    signal that the Scorer itself is broken.
    """
    report = record.aggregate
    lines: list[str] = [
        f"Eval run: {report.project}",
        f"{_INDENT}timestamp:      {report.run_timestamp.isoformat()}",
        f"{_INDENT}config version: {report.config_version}",
        "",
        f"{_INDENT}cases:     {report.total_cases}",
        f"{_INDENT}passed:    {report.pass_count}",
        f"{_INDENT}failed:    {report.fail_count}",
        f"{_INDENT}errored:   {report.error_count}",
        f"{_INDENT}pass rate: {report.pass_rate:.1%}",
    ]

    lines.append("")
    if report.metrics:
        lines.append("Metrics:")
        for name in sorted(report.metrics):
            aggregated = report.metrics[name]
            lines.append(
                _format_metric_line(
                    name,
                    aggregated.value,
                    aggregated.kind.value,
                    aggregated.gated,
                )
            )
    else:
        # An empty metrics block is meaningful, not a rendering gap: it
        # means no non-error case reported any declared metric, so the
        # Aggregator correctly omitted them all rather than inventing
        # zeros. Say so explicitly instead of showing nothing.
        lines.append("Metrics: none reported (no case produced a declared metric).")

    notable = [
        result
        for result in record.results
        if result.status in (CaseStatus.FAIL, CaseStatus.ERROR)
    ]
    if notable:
        lines.append("")
        lines.append("Cases needing attention:")
        lines.extend(
            _format_failure_line(r.case_id, r.status, r.error_detail) for r in notable
        )

    if report.error_count:
        lines.append("")
        lines.append(
            f"Note: {report.error_count} case(s) errored — the Scorer itself "
            "failed on these, which is distinct from the agent under test "
            "producing a wrong answer. Errored cases contribute no metric "
            "values."
        )

    return "\n".join(lines)
