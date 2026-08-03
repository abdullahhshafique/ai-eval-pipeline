"""Tests for the Report Writer (report_writer.py).

Phase 1's exit criterion is that a human can read a report and trust it
without cross-checking source code — which means the summary must name the
specific cases that failed/errored, keep `error` visibly distinct from
`fail` (Rules.md §5), and the JSON must round-trip losslessly back into a
RunRecord (that's what Phase 3's regression gate will diff against).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from eval_pipeline.core.models import (
    AggregateReport,
    AggregationKind,
    CaseStatus,
    MetricAggregate,
    RawResult,
    RunRecord,
)
from eval_pipeline.core.report_writer import format_human_summary, write_json_report

_TS = datetime(2026, 8, 1, 12, 0, 0, tzinfo=UTC)


def _record() -> RunRecord:
    report = AggregateReport(
        project="demo",
        run_timestamp=_TS,
        config_version=2,
        total_cases=3,
        pass_count=1,
        fail_count=1,
        error_count=1,
        pass_rate=1 / 3,
        metrics={
            "task_completed": MetricAggregate(
                value=0.5, kind=AggregationKind.RATE, gated=True
            ),
            "score": MetricAggregate(
                value=0.25, kind=AggregationKind.MEAN, gated=False
            ),
        },
    )
    results = [
        RawResult(
            case_id="ok", status=CaseStatus.PASS, metrics={"task_completed": True}
        ),
        RawResult(
            case_id="nope", status=CaseStatus.FAIL, metrics={"task_completed": False}
        ),
        RawResult(
            case_id="boom",
            status=CaseStatus.ERROR,
            error_detail="boom happened\nstack line two",
        ),
    ]
    return RunRecord(aggregate=report, results=results)


def test_json_round_trips_losslessly(tmp_path: Path) -> None:
    record = _record()
    path = tmp_path / "run.json"
    write_json_report(record, path)
    back = RunRecord.model_validate_json(path.read_text(encoding="utf-8"))
    assert back == record


def test_summary_reports_counts_and_distinct_error() -> None:
    text = format_human_summary(_record())
    assert "cases:     3" in text
    assert "passed:    1" in text
    assert "failed:    1" in text
    assert "errored:   1" in text  # never folded into failed
    assert "pass rate: 33.3%" in text


def test_summary_lists_gated_metric_and_marks_it() -> None:
    text = format_human_summary(_record())
    assert "task_completed: 0.5000 (rate)  [gated]" in text
    assert "score: 0.2500 (mean)" in text


def test_summary_names_failing_and_erroring_cases() -> None:
    text = format_human_summary(_record())
    # The specific case ids must appear so a human can act without re-running.
    assert "nope" in text
    assert "boom" in text
    # First line of the error detail is shown; the traceback tail is not.
    assert "boom happened" in text
    assert "stack line two" not in text


def test_summary_empty_metrics_says_so() -> None:
    record = _record()
    report = record.aggregate.model_copy(update={"metrics": {}})
    text = format_human_summary(RunRecord(aggregate=report, results=record.results))
    assert "none reported" in text
