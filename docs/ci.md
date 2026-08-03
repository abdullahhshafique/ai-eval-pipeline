# CI Integration — Regression Gating (Phase 3)

How to wire a project into the harness's CI regression gate, and how the
gate decides pass/fail. Read PRD.md §6 and Architecture.md §6 first for the
"why"; this is the operational "how."

---

## The gate, in one paragraph

`evalctl run --ci` runs the project's eval suite, compares its **gated**
metrics against the project's **pinned baseline**, and exits with a distinct
code if any gated metric moved in the wrong direction by more than its
allowed threshold. It only ever runs in CI mode — a plain local `evalctl
run` never gates (Rules.md §13).

Exit codes:

| code | meaning |
|---|---|
| `0` | run succeeded, and (in `--ci`) no gated metric regressed |
| `1` | execution error (bad config, unresolvable Scorer, unknown case, unreadable baseline, bad `--threshold`) — nothing to do with scores |
| `2` | bad CLI invocation (argparse) |
| `3` | **CI regression** — at least one gated metric moved past its threshold |

## Key concepts

**Gated vs informational.** Only metrics whose `MetricSpec.gated` is `True`
can fail the build. `CodingAgentScorer` gates `task_completed` and
`loop_failed`; `search_precision` / `search_recall` are informational
(reported, never gating).

**Direction.** Each metric declares `direction`: `HIGHER_BETTER` (default —
precision, recall, task completion) or `LOWER_BETTER` (`loop_failed`, a
failure *rate*: if it goes **up**, that's a regression). The gate reads the
direction from the metric, never guesses from the name.

**Baseline.** The comparison point is the pinned baseline at
`eval_runs/<project>/baseline.json`. It is local state (gitignored), moved
only deliberately:

- The **first-ever CI run** has no baseline → passes by default and pins
  itself as the new baseline.
- `evalctl run --save-baseline` re-pins the baseline to the current run.
- `--baseline PATH` reads the baseline from an explicit JSON file instead
  (useful when a CI checkout doesn't carry the history dir).

**Thresholds.** Default is `0` — any movement in the worse direction fails.
Widen per metric with a repeatable flag:

```
evalctl run --config <cfg> --ci --threshold search_precision=0.05
```

Deterministic Scorers (the coding-agent replay) keep `0`. A flaky LLM-backed
Scorer should raise its thresholds to absorb run-to-run variance rather than
disabling the gate (PRD §10).

## Onboarding a new project's CI

1. Implement the project's Scorer + `eval_config.yaml` (see README).
2. Declare which metrics gate and their `direction` in `metric_specs`.
3. Copy `.github/workflows/eval.yml`, changing the `--config` path to the
   project's own config.
4. On first CI run the job passes and primes the baseline cache. Subsequent
   runs gate against it. To accept a deliberate quality change, rerun with
   `--save-baseline` once (locally or via a one-off workflow dispatch).

## The provided workflow

`.github/workflows/eval.yml` runs on push/PR to `main` (plus manual
dispatch). Because the pinned baseline is gitignored local state, the
workflow persists it across runs via the Actions cache
(`eval-baseline-${{ github.ref_name }}`), restoring `main`'s baseline on PR
runs so a branch is judged against main's last-known-good numbers.

## Verifying the gate works (per Phase 3 DoD)

The enforced behaviors, all covered in `tests/cli/test_ci_flow.py`:

- first CI run passes and **establishes** the baseline;
- a non-regressing run passes;
- a deliberately-regressed run exits `3` and prints `FAIL` with the
  regressed metric named;
- `--ci` rejects `--case` (a single-case run is not a valid signal);
- informational metrics never fail the gate.
