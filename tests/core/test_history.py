"""Tests for the Run History Store (history.py).

Phases.md Phase 1 requires save/retrieve; Phase 3 will use get_baseline().
The one rule worth pinning down hard is recency ordering: history must
return runs oldest-first by timestamp, and that ordering comes purely from
filenames, so each test uses a distinct timestamp.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from eval_pipeline.core.aggregator import aggregate
from eval_pipeline.core.history import (
    HistoryError,
    get_baseline,
    list_runs,
    load_run,
    save_run,
)
from eval_pipeline.core.models import (
    AggregationKind,
    CaseStatus,
    MetricSpec,
    RawResult,
    RunRecord,
)

_BASE_TIME = datetime(2026, 8, 1, 12, 0, 0, tzinfo=UTC)


def _record(project: str, ts: datetime, pass_: bool = True) -> RunRecord:
    results = [
        RawResult(
            case_id="c1",
            status=CaseStatus.PASS if pass_ else CaseStatus.FAIL,
            metrics={"task_completed": pass_},
        )
    ]
    report = aggregate(
        project=project,
        config_version=1,
        results=results,
        metric_specs=[
            MetricSpec(name="task_completed", kind=AggregationKind.RATE, gated=True)
        ],
        run_timestamp=ts,
    )
    return RunRecord(aggregate=report, results=results)


def test_save_and_list_round_trip(tmp_path: Path) -> None:
    rec = _record("proj", _BASE_TIME)
    path = save_run(rec, history_dir=tmp_path)
    assert path.exists()
    runs = list_runs("proj", history_dir=tmp_path)
    assert runs == [path]
    loaded = load_run(path)
    assert loaded.aggregate.project == "proj"


def test_list_runs_oldest_first(tmp_path: Path) -> None:
    t0 = _BASE_TIME
    save_run(_record("proj", t0 + timedelta(seconds=3)), history_dir=tmp_path)
    save_run(_record("proj", t0 + timedelta(seconds=1)), history_dir=tmp_path)
    save_run(_record("proj", t0 + timedelta(seconds=2)), history_dir=tmp_path)
    names = [p.name for p in list_runs("proj", history_dir=tmp_path)]
    assert names == sorted(names)


def test_get_baseline_returns_most_recent(tmp_path: Path) -> None:
    save_run(_record("proj", _BASE_TIME + timedelta(seconds=1)), history_dir=tmp_path)
    newest = save_run(
        _record("proj", _BASE_TIME + timedelta(seconds=2)), history_dir=tmp_path
    )
    baseline = get_baseline("proj", history_dir=tmp_path)
    assert baseline is not None
    assert baseline.aggregate.run_timestamp == _BASE_TIME + timedelta(seconds=2)
    assert newest.name in str(list_runs("proj", history_dir=tmp_path)[-1])


def test_get_baseline_none_when_no_runs(tmp_path: Path) -> None:
    assert get_baseline("nobody", history_dir=tmp_path) is None


def test_list_runs_empty_for_unknown_project(tmp_path: Path) -> None:
    assert list_runs("nobody", history_dir=tmp_path) == []


def test_load_run_malformed_file_raises_history_error(tmp_path: Path) -> None:
    bad = tmp_path / "proj" / "notjson.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{ this is not valid json", encoding="utf-8")
    with pytest.raises(HistoryError, match="not a valid run record"):
        load_run(bad)


def test_project_name_with_separator_rejected(tmp_path: Path) -> None:
    rec = _record("evil/proj", _BASE_TIME)
    with pytest.raises(HistoryError, match="not usable as a directory"):
        save_run(rec, history_dir=tmp_path)
