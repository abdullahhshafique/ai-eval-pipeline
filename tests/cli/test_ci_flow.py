"""End-to-end CLI tests for Phase 3 CI gating through `evalctl run`.

These exercise the three flows Phases.md names as the Phase 3 exit
criteria, driven through the CLI against a mock scorer whose score can be
set per-run (via an env var a test controls):
  - first CI run passes by default and ESTABLISHES the baseline
  - a non-regressing run passes
  - a deliberately-regressed run FAILS (exit code 3) and does not silently
    pass
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from eval_pipeline.cli.main import main
from eval_pipeline.core.models import (
    AggregationKind,
    CaseStatus,
    MetricDirection,
    MetricSpec,
    RawResult,
    TestCase,
)
from eval_pipeline.core.scorer import Scorer

# A scorer whose task_completed value the test flips via an env var, so the
# same config exercises pass and regression without two configs.
CONFIG_YAML = """
config_version: 1
project: ci-flow-demo
scorer: "tests.cli.test_ci_flow:_EnvScorer"
cases:
  - id: the-case
    input: {}
    golden: {}
"""

_ENV = "CI_FLOW_PASS"


class _EnvScorer(Scorer):
    """Passes iff the CI_FLOW_PASS env var is '1'. Deterministic per run."""

    @property
    def metric_specs(self) -> list[MetricSpec]:
        return [
            MetricSpec(
                name="task_completed",
                kind=AggregationKind.RATE,
                gated=True,
                direction=MetricDirection.HIGHER_BETTER,
            )
        ]

    def score_case(self, case: TestCase) -> RawResult:
        ok = os.environ.get(_ENV, "1") == "1"
        return RawResult(
            case_id=case.id,
            status=CaseStatus.PASS if ok else CaseStatus.FAIL,
            metrics={"task_completed": ok},
        )


@pytest.fixture()
def config(tmp_path: Path) -> Path:
    path = tmp_path / "eval_config.yaml"
    path.write_text(CONFIG_YAML, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _pass_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_ENV, "1")


def _run(config: Path, hist: Path, *extra: str) -> int:
    return main(["run", "--config", str(config), "--history-dir", str(hist), *extra])


def test_first_ci_run_passes_and_establishes_baseline(
    config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hist = tmp_path / "hist"
    code = _run(config, hist, "--ci")
    assert code == 0
    out = capsys.readouterr().out
    assert "no baseline" in out
    assert "Established first CI baseline" in out
    assert (hist / "ci-flow-demo" / "baseline.json").exists()


def test_non_regressing_second_run_passes(
    config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hist = tmp_path / "hist"
    assert _run(config, hist, "--ci") == 0
    capsys.readouterr()
    assert _run(config, hist, "--ci") == 0  # same score: should pass


def test_regressing_run_fails_ci(
    config: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hist = tmp_path / "hist"
    assert _run(config, hist, "--ci") == 0  # establishes baseline at 1.0
    capsys.readouterr()
    monkeypatch.setenv(_ENV, "0")  # force a regression to 0.0
    code = _run(config, hist, "--ci")
    assert code == 3  # distinct regression exit code
    out = capsys.readouterr().out
    assert "FAIL" in out
    assert "task_completed" in out


def test_ci_rejects_single_case(
    config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = _run(config, tmp_path, "--ci", "--case", "the-case")
    assert code == 1
    assert "cannot be combined" in capsys.readouterr().err


def test_threshold_flag_widens_gate(
    config: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hist = tmp_path / "hist"
    assert _run(config, hist, "--ci") == 0
    capsys.readouterr()
    monkeypatch.setenv(_ENV, "0")
    # task_completed drops 1.0 -> 0.0, but a huge threshold absorbs it.
    code = _run(config, hist, "--ci", "--threshold", "task_completed=2.0")
    assert code == 0


def test_save_baseline_pins_a_run(
    config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hist = tmp_path / "hist"
    code = _run(config, hist, "--save-baseline")
    assert code == 0
    assert "Pinned as CI baseline" in capsys.readouterr().out
    assert (hist / "ci-flow-demo" / "baseline.json").exists()


def test_explicit_baseline_file_used_when_given(
    config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hist = tmp_path / "hist"
    assert _run(config, hist, "--save-baseline") == 0  # pin baseline at 1.0
    baseline_file = hist / "ci-flow-demo" / "baseline.json"
    capsys.readouterr()
    # Compare a run against the baseline file at a DIFFERENT history dir.
    other_hist = tmp_path / "other"
    code = _run(config, other_hist, "--ci", "--baseline", str(baseline_file))
    assert code == 0


def test_malformed_threshold_flag_errors(
    config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = _run(config, tmp_path, "--ci", "--threshold", "not-a-pair")
    assert code == 1
    assert "Malformed --threshold" in capsys.readouterr().err
