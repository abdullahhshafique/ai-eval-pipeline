# Phases.md — AI Evaluation Pipeline

No hard external deadline (matches coding-agent's timeline approach) — phases are sequenced by dependency, not calendar date. Dates below are placeholders to fill in once work actually starts.

---

## Phase 0 — Core Contract & Aggregator
**Objective:** the non-negotiable foundation — the `Scorer` interface, `RawResult`/`TestCase` schemas, and the Aggregator's central stat computation. Nothing else in this project matters if this phase is wrong, because every later phase builds on this contract.

**Epics/features (all P0):**
- `Scorer` ABC definition
- `TestCase`, `RawResult`, `EvalConfig`, `AggregateReport`, `MetricSpec` data models (pydantic)
- Aggregator pure functions: mean, median, pass-rate, custom-declared aggregation per `MetricSpec`
- Config Loader with schema validation and clear error messages

**Definition of Done:**
- All data models pass mypy --strict with zero warnings
- Aggregator has unit test coverage for every aggregation type it supports, including edge cases (empty result set, all-error run, single case)
- A fake/mock Scorer can be registered and produce a correct `AggregateReport` end-to-end in a test

**Dependencies:** none — this is the starting point.

**Risks:** getting the `Scorer`/`RawResult` contract wrong here is expensive to fix later, since every project Scorer built against it would need rework. Mitigation: keep the contract intentionally minimal in Phase 0 (raw output only, opaque `input`/`golden`/`raw_output` fields) rather than over-specifying — opaque fields mean future projects can't be blocked by a contract that didn't anticipate their data shape.

**Resource allocation:** Abdullah, solo.

**Deliverables:** `Scorer` ABC + data models + Aggregator module, all with passing unit tests; no CLI or CI integration yet.

**Exit criteria / Go-No-Go:** Aggregator correctly computes stats from a hand-constructed list of `RawResult`s in a test, matching hand-calculated expected values exactly. If this doesn't hold, do not proceed to Phase 1.

---

## Phase 1 — CLI & Local Run Path
**Objective:** make the harness usable locally — `evalctl run <project>` works end-to-end against a real (not mock) Scorer for the first time.

**Epics/features (all P0):**
- `evalctl` CLI (`run`, `run --case`, `history` subcommands)
- Report Writer (JSON + human-readable output)
- Run History Store (flat JSON files) with `save_run` / basic retrieval

**Definition of Done:**
- `evalctl run coding-agent` executes successfully against a real `CodingAgentScorer` (built in Phase 2, so this phase's DoD technically completes alongside Phase 2 — see dependency note below)
- CLI never fails/exits non-zero due to scores alone, only due to genuine execution errors (per explicit local-vs-CI decision)
- JSON report output validated against the `AggregateReport` schema

**Dependencies:** requires Phase 0 complete. Practically overlaps with Phase 2 (needs a real Scorer to test against meaningfully), but is scoped as CLI/plumbing work independent of any one project's Scorer logic.

**Risks:** CLI ergonomics might need iteration once actually used day-to-day. Mitigation: not a blocker — CLI interface can evolve without touching the core contract from Phase 0.

**Resource allocation:** Abdullah, solo.

**Deliverables:** working `evalctl` binary/script, JSON + human-readable reports on disk under `eval_runs/<project>/`.

**Exit criteria / Go-No-Go:** a full local run against at least one real project (coding-agent) produces a report that a human can read and trust without cross-checking source code.

---

## Phase 2 — Coding-Agent Scorer & Re-Score
**Objective:** prove the contract on a project that wasn't built with it in mind — implement `CodingAgentScorer`, reproduce the original 16-issue test set as `eval_config.yaml`, and verify the re-scored numbers match the original Phase 3 results within tolerance.

**Epics/features (all P0):**
- `CodingAgentScorer` implementing `score_case()` for the 4 original metrics (task completion, search precision, search recall, loop failure rate)
- Migration of the original 16 GitHub issues + merged-fix ground truth into `eval_config.yaml`
- Regression test comparing harness-produced numbers against original ad-hoc-script numbers

**Definition of Done:**
- All 16 original test cases present in config, correctly mapped
- Re-scored numbers match original Phase 3 numbers within the agreed tolerance (blocked on PRD Open Question — tolerance must be defined before this phase can formally close)
- Original ad-hoc scoring scripts remain available for cross-reference until this is confirmed, then archived

**Dependencies:** requires Phase 0 and Phase 1 complete. Also requires the original 16-issue dataset (click/jinja/werkzeug issues, merged-fix SHAs) to still be available/reconstructable — flagged as an assumption in the PRD.

**Risks:** the re-score might not match original numbers exactly due to subtle differences in how the ad-hoc scripts computed things versus the new central Aggregator. Mitigation: if a mismatch is found, the priority is diagnosing *why* — a divergence here indicates the original scripts either did something the Aggregator doesn't (needs Aggregator fix) or vice versa (needs to update historical numbers), and either resolution requires Abdullah's explicit decision, not a silent pick.

**Resource allocation:** Abdullah, solo.

**Deliverables:** `CodingAgentScorer` module, `coding-agent/eval_config.yaml`, passing regression test, updated coding-agent documentation noting the re-score.

**Exit criteria / Go-No-Go:** regression test passes within tolerance. If it doesn't pass after reasonable investigation, this is a hard stop — do not proceed to Phase 3 with an unresolved discrepancy in the flagship proof-of-concept.

---

## Phase 3 — CI Integration & Regression Gating
**Objective:** wire the harness into GitHub Actions with real regression gating, closing the loop on "every project scored consistently, automatically."

**Epics/features:**
- P0: GitHub Actions workflow invoking `evalctl run <project> --ci`
- P0: CI Regression Gate comparing gated metrics against stored baseline
- P0: first-CI-run-passes-by-default-and-establishes-baseline behavior
- P1: workflow reports failures in a way that's readable directly in the GitHub Actions UI (not just buried in a JSON artifact)

**Definition of Done:**
- A deliberately-regressed test run (e.g., a mock Scorer change that lowers a gated metric) causes the CI workflow to fail
- A non-regressing run passes and updates the baseline
- Workflow runs successfully on coding-agent's actual repo

**Dependencies:** requires Phase 0–2 complete (needs a real Scorer and real baseline data to test the gate meaningfully).

**Risks:** flaky LLM-based scoring could cause false-positive regression failures. Mitigation: regression thresholds (PRD Open Question) are deliberately not zero-tolerance, to absorb expected run-to-run variance without disabling the gate's usefulness entirely.

**Resource allocation:** Abdullah, solo.

**Deliverables:** working `.github/workflows/eval.yml` (or equivalent), demonstrated pass and fail cases, documentation on how to onboard a new project's CI workflow.

**Exit criteria / Go-No-Go:** the gate correctly fails on a known regression and correctly passes on a known non-regression, tested explicitly (not just assumed from code review).

---

## Phase 4 — Documentation & Handoff for Future Projects
**Objective:** make it trivial for Project 3 (and every project after) to onboard onto this harness without re-deriving the pattern from scratch.

**Epics/features:**
- P1: README section (or standalone onboarding doc) walking through "how to add a new project's Scorer + config"
- P1: worked example beyond coding-agent (even a toy/synthetic project) demonstrating the pattern generalizes to a genuinely different output type (e.g., something closer to a multi-agent trace, given the "broad output types" requirement)
- P2: cross-project dashboard (explicitly deferred per PRD scope)

**Definition of Done:**
- Onboarding doc exists and is followable without Abdullah's live explanation
- At least one non-coding-agent example (even synthetic) proves the "broad output type" claim isn't just theoretical

**Dependencies:** requires Phase 0–3 complete.

**Risks:** without a second real example beyond coding-agent, "broad" is unproven — a single data point (diff-matching) doesn't validate that the contract genuinely generalizes to trace-matching or semantic-matching. Mitigation: this phase deliberately includes a synthetic second example specifically to stress-test the contract before Project 3 depends on it.

**Resource allocation:** Abdullah, solo.

**Deliverables:** onboarding documentation, one additional worked (even if synthetic) Scorer example.

**Exit criteria / Go-No-Go:** Abdullah can read the onboarding doc cold and correctly build a new project's Scorer + config without referring back to this Phases.md or Architecture.md for anything beyond the documented contract.

---

## Deploying on GitHub and LinkedIn
- **GitHub:** repo public, mirroring coding-agent's structure — README with install/usage/architecture/reproducibility sections, same as coding-agent's existing public repo.
- **LinkedIn:** framed the same way coding-agent was — honest reporting, including that the coding-agent re-score is the actual proof point (not a synthetic demo), consistent with the "no demos without numbers" ethos. Content pipeline infrastructure already exists ([[lace]] / the automated LinkedIn content engine) and can be used to draft this announcement once Phase 2 (the re-score) is complete, since that's the milestone with an actual before/after number to show.

---

## Phase Retrospective Log

- **Phase 0:** Core contract landed clean on first pass. The pre-aggregation guard on `RawResult` (rejecting `mean_*`/`*_rate`/`pass_rate` field names at the type level) turned out to be the highest-leverage piece — it makes the central-aggregation rule un-violable in CI rather than a review-time hope. 42 tests, 99% coverage, mypy --strict clean.
- **Phase 1:** Built CLI + orchestrator + registry + history + report writer. The one friction point: the initial `pyproject.toml` declared the `evalctl` entry point as `cli.main:main`, but `main()` returns an int — needed a `cli()` shim for a clean process exit code. Single-case runs deliberately don't persist to history (avoids a partial run masquerading as a baseline). Verified end-to-end against a real importable Scorer.
- **Phase 2:** The straightforward re-score plan failed on contact with reality — task-completion was a *manual* judgment and the agent reads live GitHub HEAD, so a fresh re-run can't reproduce the published numbers. Resolved by migrating the frozen original per-case outcomes into `eval_config.yaml`'s `golden` and scoring deterministically (replay mode default, live mode opt-in). This made the regression test exact (tolerance 0.0) and fully reproducible — stronger than the original tolerance-based plan. The two PRD §10 open questions closed by decision: exact tolerance; `task_completed` + `loop_failed` gate CI.
- **Phase 3:** The important bug surfacing here was *direction*: the gated `loop_failed` metric is a failure **rate**, so an *increase* is a regression — the opposite of every other metric. Naive "did the value drop" comparison would have read a loop-failure increase as an improvement. Fixed with a first-class `MetricDirection` (HIGHER_BETTER/LOWER_BETTER) on MetricSpec/MetricAggregate rather than name-sniffing. First-run-passes-by-default verified live; a deliberately-regressed run exits 3 with the metric named.
- **Phase 4:** README, onboarding doc, and a second worked Scorer (`TraceAgentScorer`) proving the contract generalizes to a genuinely different output shape (multi-step trace ordering) including a LOWER_BETTER gated metric. Caught my own hand-computed config-header numbers being wrong (order_inversions 4/4=1.0, not 0.75 as first written) because the test asserted against hand-calculation — the exact-aggregation discipline paying off again.
