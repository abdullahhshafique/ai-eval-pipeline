# PRD.md — AI Evaluation Pipeline

**Project 2 of the Agentic Software House track**
**Owner:** Abdullah Shafique
**Status:** Draft — pre-build
**Last updated:** 2026-08-01

---

## 1. Problem Statement & Context

### The pain
Project 1 ([[coding-agent]]) shipped with a real Phase 3 evaluation — 16 closed GitHub issues scored against merged-fix ground truth, producing honest numbers (6.2% task completion, 13% search precision, 34% search recall, 0% loop failure). Those numbers were computed by **ad-hoc scripts written specifically for that project**. There is no reusable infrastructure behind them.

Projects 3 through 13 in the agentic-software-house track will each produce agents that make autonomous decisions — code patches, multi-step orchestration plans, retrieval results, generated content. Without a shared way to score these outputs, every project either:
1. Reinvents scoring logic from scratch (time cost, inconsistent rigor), or
2. Gets evaluated by eyeballing outputs (the exact failure mode this project exists to prevent), or
3. Reports numbers that aren't comparable project-to-project, which undermines the portfolio's "no demos without numbers" credibility if a reviewer notices task-completion is defined differently every time.

### Why now
This must be built **before** Project 3, not after. Retrofitting an eval harness onto 12 already-built projects is strictly more expensive than building the harness once and having every project since design against its contract. Project 1 is being re-scored through this harness specifically to prove the contract works on a project that wasn't built with it in mind.

### Why this, why here
Abdullah's stated engineering ethos is "no demos without numbers." This harness is the infrastructure that makes that ethos enforceable at scale rather than a one-off discipline per project.

---

## 2. Success Metrics / KPIs

Since this is a solo portfolio infrastructure project (not a product with external users), success is measured structurally, not by adoption metrics:

| Metric | Target |
|---|---|
| Projects successfully onboarded (Scorer implemented + config written) | Coding-agent (retroactive) + 100% of Projects 3–13 going forward |
| Coding-agent re-score matches original Phase 3 numbers | Within measurement tolerance (see Open Questions — tolerance TBD) for all 4 original metrics |
| Harness-added overhead per new project | A new project's Scorer + eval_config.yaml is buildable in under a day of work (soft target, not hard-gated) |
| CI regression catch rate | Any run scoring below stored baseline on a gated metric fails the CI job — 100% of the time, no silent passes |
| Cross-project comparability | Every project's report includes the same top-level fields (pass-rate, run timestamp, config version) regardless of domain |

There is no DAU/NPS-style metric here — this is developer tooling for a team of one, so "does it work reliably and get used for every project" is the real bar.

---

## 3. User Stories / Use Cases

**P0 — must work at launch**
- As Abdullah, I want to define a set of test cases with golden answers for a project in a YAML file, so that I don't have to write bespoke Python fixtures per project.
- As Abdullah, I want to run `evalctl run coding-agent` locally and get back per-case scores plus aggregate stats, so I can check agent quality without eyeballing output.
- As Abdullah, I want the harness to compute aggregate stats (mean, median, pass-rate) the same way for every project, so numbers are comparable across the portfolio.
- As Abdullah, I want coding-agent's existing 4 metrics preserved exactly when re-scored through this harness, so the Phase 3 numbers I already published stay valid and comparable.
- As a CI pipeline, I want to run the eval suite on push/PR and fail the build if scores regress below a stored baseline, so quality regressions are caught before merge.

**P1 — needed soon, not launch-blocking**
- As Abdullah, I want to add a new metric to an existing project's Scorer without breaking or invalidating its historical results.
- As Abdullah, I want a persisted history of runs per project, so I can see a metric trend over time, not just the latest run.
- As Abdullah, I want the CLI to tell me clearly which specific test cases failed and why, not just an aggregate percentage.

**P2 — future, not in this build**
- As Abdullah, I want a dashboard visualizing metric trends across all 13 projects in one place.
- As Abdullah, I want the harness to suggest which test cases are flaky (inconsistent pass/fail across identical re-runs).

---

## 4. Personas

This is a solo portfolio project. There is no external user base. Personas below are illustrative of Abdullah's own future usage contexts, matching the pattern already established in coding-agent's PRD.

**Persona: "Builder Abdullah" (primary)**
- Goal: ship Project N of 13, needs to know objectively whether it's good enough to move to the next phase.
- Frustration: without this harness, every project needs its own scoring code written from scratch, which is slow and produces numbers a reviewer could reasonably distrust as cherry-picked.
- Context: working alone, time-constrained, values honest-but-unflattering numbers over polished-but-hollow demos.

**Persona: "Reviewer Abdullah" (secondary — future self / portfolio reviewer)**
- Goal: 6 months from now, look at Project 7's eval report and trust the number without re-deriving how it was computed.
- Frustration: if every project's report format and stat computation differs, cross-project comparison requires re-reading source code each time.
- Context: skimming a portfolio, needs each report to be self-explanatory.

**Persona: "CI Pipeline"** (non-human but a real actor in the system)
- Goal: catch a regression before it merges to main.
- Frustration: doesn't care about nuance, needs a clean pass/fail signal per run.
- Context: runs unattended, no human in the loop to interpret ambiguous output.

---

## 5. Scope & Out-of-Scope

### In scope (MVP)
- Scorer interface (abstract contract) that any project implements.
- YAML/JSON-based test case + golden-answer definition per project.
- Central harness-side computation of aggregate stats (mean, median, pass-rate) from raw per-case Scorer output.
- CLI (`evalctl`) for local runs.
- GitHub Actions integration for CI runs with regression gating against a stored baseline.
- Coding-agent Scorer implementation, preserving its 4 existing metrics, re-scored against its existing 16-issue test set.
- Structured JSON report output per run (machine-readable) plus a human-readable summary.
- Local run history persistence (so CI has something to diff against).

### Out of scope (future phases)
- Cross-project dashboard/visualization (P2).
- Flaky-test detection.
- Scorers for Projects 3–13 (this project ships the harness + coding-agent's Scorer only; each future project builds its own Scorer against this contract as part of its own build).
- Auto-remediation (harness reports regressions, does not attempt to fix them).
- Multi-user/team features (access control, shared dashboards) — this is single-operator tooling.
- Real-time/streaming evaluation — all evals are batch runs.

---

## 6. Functional Requirements

### Scorer interface
- Every project implements a `Scorer` class exposing a `score_case(case: TestCase) -> RawResult` method.
- `RawResult` contains raw, unaggregated output only — no mean/pass-rate computation inside a Scorer. This is a hard rule (see [[eval-pipeline]] architecture decision), not a suggestion.
- A Scorer must not swallow exceptions — a scoring failure on one case must be captured as a failed result, not crash the whole run or silently skip.

### Test case definition
- Each project has an `eval_config.yaml` (or `.json`) defining: test case ID, input, golden/expected answer, and any case-specific metadata (e.g., "issue #123, merged fix commit SHA").
- Config format is versioned (a `config_version` field) so historical runs can be tied to the config version that produced them — critical for the coding-agent re-score, where the original 16 issues must map 1:1 to config entries.

### Aggregation
- The harness reads all `RawResult`s from a run and computes: pass-rate, mean, median (where numeric), and any project-specific aggregate the Scorer explicitly requests via a declared aggregation type per metric.
- Coding-agent's 4 metrics (task completion, search precision, search recall, loop failure rate) must produce the same aggregation semantics they had in the original Phase 3 ad-hoc scripts.

### CLI (`evalctl`)
- `evalctl run <project>` — runs the full eval suite for a project, prints summary, writes JSON report.
- `evalctl run <project> --case <id>` — runs a single case (debug use).
- `evalctl history <project>` — shows past run summaries for trend-checking.
- CLI runs never auto-fail on regression — regression gating is CI-only, per explicit decision. A local run always exits 0 on successful execution regardless of score.

### CI integration
- GitHub Actions workflow runs `evalctl run <project> --ci` on push/PR.
- `--ci` mode compares the new run's gated metrics against the last stored baseline for that project.
- If any gated metric regresses beyond a defined threshold, the workflow fails the build.
- Non-gated metrics (informational only) are reported but do not fail the build.

### Error states & edge cases
- Missing/malformed `eval_config.yaml` → harness refuses to run, clear error naming the file and line, not a stack trace.
- A Scorer that throws mid-run → that case is recorded as `error`, distinct from `fail`; run continues for remaining cases; final report surfaces error count separately from fail count.
- Empty test case set for a project → harness refuses to run (an eval with 0 cases is not a valid signal), errors clearly.
- CI run against a project with no stored baseline yet (first-ever CI run) → passes by default, stores this run as the new baseline, logs that no comparison was made.

---

## 7. Non-Functional Requirements

- **Performance:** a full run for a project the size of coding-agent's 16-case suite completes in a time budget appropriate to what's being tested (bounded by the agent under test's own runtime, not the harness itself — the harness adds negligible overhead on top).
- **Reliability:** a single Scorer crash never takes down the whole run (see error states above).
- **Reproducibility:** given the same config version and the same agent code/model version, a re-run should produce the same pass/fail per case for deterministic scorers; non-deterministic agents (LLM-based) are expected to have some run-to-run variance, which the harness does not paper over.
- **Security:** no secrets in `eval_config.yaml` or committed reports (same "never store secrets in code" rule as coding-agent's Rules.md).
- **Portability:** harness itself has no project-specific code baked into its core — coding-agent-specific logic lives entirely inside coding-agent's Scorer implementation, not in harness internals.
- Accessibility, browser/device support, and page-load targets are not applicable — this is a CLI + CI tool, not a UI-facing product.

---

## 8. User Flow Summaries

**Flow: Adding a new project to the harness**
1. Project author (Abdullah) writes `eval_config.yaml` defining test cases + golden answers.
2. Project author implements a `Scorer` subclass with `score_case()`.
3. Author registers the Scorer with the harness (via a project registry entry).
4. Author runs `evalctl run <project>` locally to validate the setup works before committing.
5. Author adds/confirms the CI workflow step for the project.

**Flow: Local dev iteration**
1. Developer makes a change to the agent under test.
2. Developer runs `evalctl run <project>`.
3. Harness executes each test case through the Scorer, collects `RawResult`s, computes aggregates, prints summary + writes JSON report.
4. Developer reads report, iterates.

**Flow: CI regression gate**
1. Push/PR triggers GitHub Actions workflow.
2. Workflow runs `evalctl run <project> --ci`.
3. Harness loads last stored baseline for the project, runs the suite, compares gated metrics.
4. If regression beyond threshold on any gated metric → workflow fails, PR blocked.
5. If no regression → workflow passes, new run becomes the new baseline.

---

## 9. Assumptions & Dependencies

- Assumes GitHub Actions is the CI platform (matches coding-agent's existing public-repo setup).
- Assumes each project under test is independently runnable in a way a Scorer can invoke (i.e., the agent itself has a callable interface — this PRD does not solve "how do I invoke Project 7's agent," that's each project's own responsibility to expose).
- Assumes coding-agent's original 16-issue test set (click/jinja/werkzeug issues) and their merged-fix ground truth are still available/reconstructable for the re-score.
- No third-party evaluation APIs (e.g., LangSmith, Braintrust) are assumed — this is a from-scratch harness, consistent with coding-agent's from-scratch tool architecture.
- Depends on Python 3.11+ and the same tooling stack as coding-agent (pytest, mypy --strict, etc.).

---

## 10. Open Questions

| Question | Owner | Status |
|---|---|---|
| What numeric tolerance counts as "matches original Phase 3 numbers" for the coding-agent re-score — exact match, or within some %? | Abdullah | Open |
| What regression threshold triggers a CI fail (e.g., any drop at all, or drop beyond N percentage points)? | Abdullah | Open |
| Where does run history persist — flat JSON files in-repo, SQLite, something else? | Abdullah | Open (Architecture.md proposes an option, needs confirmation) |
| Which of coding-agent's 4 metrics (if any) are CI-gated vs. informational-only? | Abdullah | Open |

---

## 11. Glossary

- **Scorer** — a project-specific class implementing the scoring contract; owns domain logic (diff-match, semantic-match, trace-match, etc.), returns raw per-case results only.
- **RawResult** — the unaggregated output of scoring a single test case; the only thing a Scorer is allowed to return.
- **eval_config.yaml** — the declarative file per project defining test cases and golden/expected answers.
- **Gated metric** — a metric that, if regressed, fails a CI run.
- **Informational metric** — a metric that is reported but does not fail CI on regression.
- **Baseline** — the stored prior run used as the comparison point for regression detection (CI-only).
- **Golden answer** — the known-correct expected output for a test case (e.g., coding-agent's merged-fix ground truth).
