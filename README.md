# AI Evaluation Pipeline (`eval-pipeline`)

A pluggable, from-scratch evaluation harness for scoring agent outputs across
the agentic-software-house project track. One contract, one aggregation
engine, one regression gate — so every project reports numbers you can
compare, instead of each project hand-rolling scoring scripts.

**Why this exists.** Project 1 ([coding-agent]) shipped a real Phase 3
evaluation — 16 closed GitHub issues scored against merged-fix ground truth —
computed by ad-hoc scripts written only for that project. Projects 3–13
would each have reinvented that, producing numbers nobody could cross-check.
This harness is the shared infrastructure: a project's Scorer answers *"what
happened on this one case"* and the harness owns *everything else*
(aggregation, reports, history, CI gating), so "6.2% task completion" means
the same thing everywhere.

Design and decisions: [`docs/PRD.md`](docs/PRD.md) (why),
[`docs/Architecture.md`](docs/Architecture.md) (how),
[`docs/Rules.md`](docs/Rules.md) (engineering standards),
[`docs/Phases.md`](docs/Phases.md) (build sequencing).

---

## The core idea

> **Scorers are dumb, the harness is smart.**

A project's `Scorer` implements `score_case() -> RawResult` — raw per-case
verdicts **only**. It never computes a mean, a rate, or a pass-rate; that is
enforced at the type level (`RawResult` rejects field names that look
pre-aggregated). The central Aggregator is the *only* place statistics are
computed, which is what makes numbers comparable across projects.

```
eval_config.yaml ──load──> Harness Core ──score_case()──> Project Scorer
                              │                              │
                              │<──────── RawResult ──────────┘
                              ▼
                        Aggregator (mean / median / rate)
                              ▼
                    Report Writer (JSON + human summary)
                              ▼
            ┌─────────────────┴──────────────┐
            ▼                                ▼
      Run History Store              CI Regression Gate
      (eval_runs/<project>/)         (evalctl run --ci)
```

## Install

```bash
git clone https://github.com/abdullahhshafique/ai-eval-pipeline.git && cd ai-eval-pipeline
python -m venv venv && source venv/Scripts/activate   # or venv\Scripts on cmd
pip install -e ".[dev]"
```

Python 3.11+. Only runtime deps are `pydantic` and `pyyaml`; everything else
is dev tooling (pytest, mypy, ruff, black).

## Usage

```bash
# Full local run — human summary + JSON report, always exits 0 on success
evalctl run --config configs/trace_agent_demo/eval_config.yaml

# One case (debug) — not persisted to history; needs an explicit --out
evalctl run --config configs/coding_agent/eval_config.yaml \
    --case click-issue-3458 --out /tmp/one.json

# Past runs for trend-checking
evalctl history --config configs/coding_agent/eval_config.yaml

# CI regression gate — compares gated metrics to the pinned baseline,
# exits 3 on a regression, 0 otherwise
evalctl run --config configs/coding_agent/eval_config.yaml --ci

# Pin the current run as the CI baseline (first time, or to accept a change)
evalctl run --config configs/coding_agent/eval_config.yaml --save-baseline
```

Full CI semantics (exit codes, thresholds, direction-aware gating, onboarding
a new project's workflow) are in [`docs/ci.md`](docs/ci.md).

## Current results — coding-agent re-score

Re-scoring Project 1's original 16-issue suite through this harness
reproduces its published Phase 3 numbers **exactly** (the proof point that
the contract works on a project not built for it):

| metric | original | harness | match | CI role |
|---|---|---|---|---|
| task completion | 6.2% (1/16) | 0.0625 | exact | gated |
| search precision | 13% | 0.1302 | exact | informational |
| search recall | 34% | 0.3438 | exact | informational |
| loop failure | 0% (0/16) | 0.0 | exact | gated |

Asserted continuously by the regression test in
`tests/scorers/test_coding_agent_scorer.py` (tolerance 0.0).

## Adding a new project (3 steps)

1. **Write `eval_config.yaml`** in your project: `config_version`, `project`,
   a `scorer` import path (`pkg.module:ClassName`), and `cases` — each with
   an `id`, opaque `input`, opaque `golden`, and optional `metadata`.
2. **Subclass `Scorer`**: implement `score_case()` (return raw per-case
   `RawResult`, catch your own errors into `status=ERROR`) and the
   `metric_specs` property (name + how to aggregate + whether CI-gated +
   direction). Never compute aggregates yourself.
3. **Run it:** `evalctl run --config <your>/eval_config.yaml`, then enable
   `--ci` in your workflow per [`docs/ci.md`](docs/ci.md).

A complete, cold-followable walkthrough — building a brand-new
trace-matching project from zero — is in
[`docs/onboarding.md`](docs/onboarding.md). Two worked examples ship in this
repo: `scorers/coding_agent.py` (diff/file matching) and
`scorers/trace_agent.py` (multi-step trace ordering, with a LOWER_BETTER
gated metric).

## Reproducibility & quality bar

- `pytest` — 129 tests; `pytest --cov` ~89% (Aggregator at 100%).
- `mypy --strict`, `ruff check`, `black --check` — all zero-warning.
- A Scorer crash never kills a run: `run_case()` converts it to an `ERROR`
  result; `error` and `fail` are reported separately and never conflated.
- No secrets in configs, reports, or history. `eval_runs/*` is gitignored
  local state.

## License

MIT — see LICENSE.
