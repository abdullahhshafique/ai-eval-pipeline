"""Tests for the evalctl CLI (cli/main.py).

The two rules these tests exist to pin down (Rules.md §13):

1. A local `run` exits 0 on any successful execution — even when some
   cases fail or the Scorer errors — and non-zero only on a genuine
   execution error (bad config, unresolvable Scorer, unknown case id).
2. `history` is observational: it lists past runs and exits 0 whether or
   not any history exists.

These drive main() through argv, not subprocess, so they stay fast and
cover the exit-code contract directly.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from eval_pipeline.cli.main import main

# A Scorer importable by path for the CLI tests. Lives here so the config's
# "scorer:" string resolves against the test suite itself.
from eval_pipeline.core.models import (
    AggregationKind,
    CaseStatus,
    MetricSpec,
    RawResult,
    TestCase,
)
from eval_pipeline.core.scorer import Scorer

_CONFIG_YAML = """
config_version: 1
project: cli-demo
scorer: "tests.cli.test_main:_RecordingScorer"
cases:
  - id: pass-case
    input: {}
    golden: {ok: true}
  - id: fail-case
    input: {}
    golden: {ok: false}
"""


class _RecordingScorer(Scorer):
    @property
    def metric_specs(self) -> list[MetricSpec]:
        return [
            MetricSpec(name="task_completed", kind=AggregationKind.RATE, gated=True)
        ]

    def score_case(self, case: TestCase) -> RawResult:
        ok = bool(case.golden.get("ok"))
        return RawResult(
            case_id=case.id,
            status=CaseStatus.PASS if ok else CaseStatus.FAIL,
            metrics={"task_completed": ok},
        )


@pytest.fixture()
def config_path(tmp_path: Path) -> Path:
    path = tmp_path / "eval_config.yaml"
    path.write_text(_CONFIG_YAML, encoding="utf-8")
    return path


class TestRunExitCodes:
    def test_successful_run_exits_zero_despite_a_failure(
        self, config_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(
            [
                "run",
                "--config",
                str(config_path),
                "--history-dir",
                str(tmp_path / "hist"),
            ]
        )
        assert code == 0  # fail-case did NOT make the run fail
        out = capsys.readouterr().out
        assert "cli-demo" in out
        assert "Report written to:" in out

    def test_missing_config_exits_nonzero(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["run", "--config", str(tmp_path / "nope.yaml")])
        assert code == 1
        assert "error" in capsys.readouterr().err.lower()

    def test_unknown_case_id_exits_nonzero(
        self, config_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["run", "--config", str(config_path), "--case", "ghost"])
        assert code == 1
        assert "ghost" in capsys.readouterr().err

    def test_bad_scorer_path_exits_nonzero(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        bad = tmp_path / "bad.yaml"
        bad.write_text(
            "config_version: 1\nproject: x\n"
            'scorer: "no.mod:Nope"\n'
            "cases:\n  - id: c\n    input: {}\n    golden: {}\n",
            encoding="utf-8",
        )
        code = main(["run", "--config", str(bad)])
        assert code == 1
        assert "error" in capsys.readouterr().err.lower()


class TestRunSingleCase:
    def test_single_case_requires_out_and_exits_zero(
        self, config_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        out_file = tmp_path / "one.json"
        code = main(
            [
                "run",
                "--config",
                str(config_path),
                "--case",
                "pass-case",
                "--out",
                str(out_file),
            ]
        )
        assert code == 0
        assert out_file.exists()

    def test_single_case_without_out_is_an_error(
        self, config_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["run", "--config", str(config_path), "--case", "pass-case"])
        assert code == 1
        assert "single-case" in capsys.readouterr().err.lower()


class TestHistory:
    def test_history_empty_exits_zero(
        self, config_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(
            ["history", "--config", str(config_path), "--history-dir", str(tmp_path)]
        )
        assert code == 0
        assert "no recorded runs" in capsys.readouterr().out.lower()

    def test_history_lists_baseline_after_a_run(
        self, config_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        hist = tmp_path / "hist"
        assert (
            main(["run", "--config", str(config_path), "--history-dir", str(hist)]) == 0
        )
        capsys.readouterr()  # clear run output
        code = main(
            ["history", "--config", str(config_path), "--history-dir", str(hist)]
        )
        assert code == 0
        out = capsys.readouterr().out
        assert "cli-demo" in out
        assert "[baseline]" in out
