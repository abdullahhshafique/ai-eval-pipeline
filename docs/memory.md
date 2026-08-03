# memory.md — AI Evaluation Pipeline

*Update this file as work progresses. It exists so a resumed session (or a different contributor — even though this is currently solo) can catch up in under a minute.*

---

## Current Project State Summary
All 5 phases (0–4) are complete and verified. Phase 0: core contract. Phase 1: CLI + local run path. Phase 2: CodingAgentScorer + 16-issue re-score reproducing the published Phase 3 numbers EXACTLY (6.2% / 13% / 34% / 0%). Phase 3: CI regression gating (`--ci`, direction-aware gate, pinned baseline, `.github/workflows/eval.yml`, docs/ci.md). Phase 4: README.md, docs/onboarding.md, and TraceAgentScorer — a synthetic second example (multi-step trace ordering with a LOWER_BETTER gated metric) proving the contract generalizes beyond diff-matching. black/ruff/mypy --strict all pass with zero warnings; 129 tests, ~90% coverage.

## Recently Completed Tasks
- **2026-08-02** — Phase 0 fully implemented: `models.py` (TestCase, RawResult, EvalConfig, MetricSpec, AggregateReport + validators), `scorer.py` (Scorer ABC + safety-wrapped `run_case()`), `aggregator.py` (pure-function stat computation), `config_loader.py` (YAML load + validation).
- **2026-08-02** — Full test suite written: `test_models.py`, `test_scorer.py`, `test_aggregator.py`, `test_config_loader.py`, `test_phase0_integration.py` — 42 tests, 99% coverage.
- **2026-08-02** — Verified clean in a genuinely isolated fresh venv (not just the working sandbox) — black, ruff, mypy --strict, and pytest all pass with zero warnings.
- **2026-08-02** — Phase 1 complete: `cli/main.py` (argparse `evalctl` with `run` / `run --case` / `history`, entry point `evalctl=eval_pipeline.cli.main:cli`), plus `core/harness.py` (`run_project` orchestrator), `core/registry.py` (`resolve_scorer` import-path resolution with typed errors), `core/history.py` (flat-JSON Run History Store under `eval_runs/<project>/`), `core/report_writer.py` (lossless JSON + human summary). Tests: `tests/core/test_{harness,registry→(in test_harness),history,report_writer}.py` and `tests/cli/test_main.py`. Verified live: `evalctl run` reproduces the coding-agent scorecard end-to-end.
- **2026-08-02** — Phase 2 complete: `configs/coding_agent/eval_config.yaml` (16 issues migrated; each `golden` carries the frozen original `orig_status`/`orig_files_found`/`orig_patch_correct` + `expected_files`), and `scorers/coding_agent.py` (CodingAgentScorer, 4 metrics mirrored 1:1; deterministic replay default + opt-in live mode). Re-score regression test reproduces the published numbers EXACTLY (tolerance 0.0).
- **2026-08-02** — Phase 3 complete: regression gate + CI wiring. `ci/regression_gate.py` (GateResult/MetricComparison, `check_regression`, `format_gate_summary`); a new `MetricDirection` (HIGHER_BETTER/LOWER_BETTER) on MetricSpec/MetricAggregate so the gate handles a failure-rate (`loop_failed`) that regresses when it goes UP; `history.set/get/clear_baseline` (pinned baseline at `eval_runs/<project>/baseline.json`, kept out of `list_runs`' glob); CLI `--ci --save-baseline --baseline --threshold` with exit code `3` for a regression; `.github/workflows/eval.yml` (baseline persisted via Actions cache); `docs/ci.md` (onboarding). Live-verified: regressed run exits 3 with the metric named, clean run exits 0, first run passes and pins.
- **2026-08-03** — Phase 4 complete: `README.md` (mission/install/usage/CI/results/reproducibility/new-project flow), `docs/onboarding.md` (cold-read walkthrough building a trace-matching project from scratch), `scorers/trace_agent.py` + `configs/trace_agent_demo/eval_config.yaml` + `tests/scorers/test_trace_agent.py` (the synthetic second example proving the contract generalizes beyond diff-matching; includes a LOWER_BETTER gated metric). Phase Retrospective Log in Phases.md filled in for all 5 phases. Caught a wrong hand-computed config-header expectation via the test (`order_inversions` 4/4=1.0, not 0.75) — corrected header to match the verified per-case counts.
- **2026-08-02** — Added PEP 561 `py.typed` marker so the package's inline types are respected by future consumers.
- **2026-08-01** — PRD.md, Architecture.md, Rules.md, Phases.md drafted and reviewed.

## Active Work Items
- None. All 5 phases (0–4) are closed. The project is feature-complete against PRD/Phases scope.

## Known Issues & Blockers
- **Live coding-agent re-run caveat:** `CodingAgentScorer(live=True)` needs the `coding_agent` package importable plus its GitHub/Groq credentials; that package is not a dependency of this repo, so live mode is exercised in tests only via a forced-import-failure path (deterministic replay is the default and is what the regression test and CI use).
- Two files were reformatted by black at the end of Phase 4 (trace_agent.py, test_trace_agent.py); no behavior change.
- No severity-tagged issues in an external tracker yet — this project doesn't have GitHub Issues set up.

## Next Immediate Steps
- Nothing blocking. Optional follow-ups: push the repo public (README/Phases retro are the portfolio-facing artifacts), wire the workflow's live coding-agent if Groq/GitHub keys are added as GitHub Actions secrets, and consider the deferred P2 cross-project dashboard if the portfolio needs trend visualization.

## Pending Decisions (resolved — recorded for the retrospective)
- **Re-score tolerance:** EXACT match (tolerance 0.0). Rationale: scoring replays the frozen original per-case outcomes, so it is deterministic; the regression test asserts exact equality with the published Phase 3 numbers.
- **CI-gated vs. informational metrics:** `task_completed` (gated) and `loop_failed` (gated); `search_precision` and `search_recall` (informational). Mirrors the example gating in Architecture.md §4.
- **Regression threshold (Phase 3, now resolved):** per-metric, default 0 (any movement in the worse direction fails). Deterministic replay keeps 0; the workflow passes `--threshold <metric>=1.0` to keep informational metrics report-only. Direction is explicit per metric (the failure-rate LOWER_BETTER fix).

## Environment State
- Python 3.11+ required (see `pyproject.toml`).
- Install with `pip install -e ".[dev]"` from the repo root (use `--break-system-packages` if on a system-managed Python, or a venv — recommended).
- No environment variables or `.env` file needed to run tests or the default (deterministic-replay) coding-agent eval. Only `CodingAgentScorer(live=True)` would need coding-agent's own `.env` (GitHub/Groq keys) — see Rules.md §10; that path is not wired into CI.
- No database, no Docker, no external services required to run tests locally.

## Recent Learnings & Gotchas
- **`chmod(0o000)` does not simulate an unreadable file when tests run as root** — root bypasses Unix permission bits entirely. If a test needs to force an `OSError` on file read, monkeypatch `Path.read_text` directly instead of relying on permission bits — see `test_unreadable_file_raises_config_error_not_os_error` in `test_config_loader.py` for the pattern.
- **`black --check` reports a violation but won't fix a line that's too long due to a string literal itself being long** — black won't split string content. Ruff's `E501` will keep flagging it until the string is actually shortened by hand.
- **A freshly `pip install -e`'d local package needs a `py.typed` marker (PEP 561) *and* a `[tool.setuptools.package-data]` entry**, or `mypy --strict` run against code that imports it (e.g. the test suite) will report `import-untyped` even though the package is first-party and fully typed.
- **Pytest will try to collect any class matching `Test*` as a test class** — our `TestCase` Pydantic model triggers a `PytestCollectionWarning`. Suppressed via `filterwarnings` in `pyproject.toml` rather than renaming the model, since the name is intentional domain vocabulary shared across PRD/Architecture/Rules.

## Links to Relevant Conversations
- This project's PRD/Architecture/Rules/Phases docs were drafted through a Claude conversation on 2026-08-01, informed by the already-completed [[coding-agent]] Phase 3 evaluation (16 GitHub issues, 4 metrics) as the retroactive proof-of-concept for this harness.

## Testing Status
All tests pass on the current state of the repo: **129 passed, ~90% total coverage, 0 warnings** across black/ruff/mypy --strict (Aggregator at 100%). Phase 2 exit criterion met: the re-score of all 16 coding-agent cases reproduces the original Phase 3 numbers exactly (task completed 6.2%, precision 0.1302, recall 0.3438, loop failure 0%). Phase 3 gate demonstrated live (regressed run exits 3, clean run exits 0, first run pins baseline). Phase 4 trace-agent demo runs end-to-end through `evalctl --ci` with hand-verified aggregates.

## Deployment Log
Not yet deployed — no CI workflow exists yet (that's Phase 3). No public repo push has happened for this project yet.
