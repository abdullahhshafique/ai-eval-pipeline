# Architecture.md — AI Evaluation Pipeline

**Companion to PRD.md. Read that first for the "why"; this is the "how."**

---

## 1. High-Level Diagram

```
                         ┌─────────────────────────┐
                         │   eval_config.yaml       │
                         │   (per project, versioned)│
                         └────────────┬────────────┘
                                      │ loaded by
                                      ▼
┌──────────────┐    invokes    ┌─────────────────┐    calls    ┌──────────────────┐
│  evalctl CLI │──────────────▶│  Harness Core   │────────────▶│  Project Scorer  │
│ (local / CI) │               │  (Orchestrator) │◀────────────│  (per-project,   │
└──────────────┘               └────────┬────────┘  RawResult  │   implements     │
                                         │                       │   Scorer ABC)    │
                                         │ aggregates              └──────────────────┘
                                         ▼                                 │
                               ┌─────────────────┐                        │ invokes
                               │  Aggregator     │                        ▼
                               │ (central stats: │              ┌──────────────────┐
                               │  mean/median/   │              │  Agent Under Test│
                               │  pass-rate)     │              │  (coding-agent,  │
                               └────────┬────────┘              │  16-agent house, │
                                        │                       │  future projects)│
                                        ▼                       └──────────────────┘
                               ┌─────────────────┐
                               │  Report Writer  │
                               │ (JSON + human-  │
                               │  readable)      │
                               └────────┬────────┘
                                        │
                          ┌─────────────┴─────────────┐
                          ▼                           ▼
                 ┌─────────────────┐         ┌─────────────────┐
                 │  Run History    │         │  CI Regression  │
                 │  Store          │────────▶│  Gate           │
                 │  (baseline      │ compare │  (CI-only)      │
                 │   lookup)       │         └─────────────────┘
                 └─────────────────┘
```

External services: GitHub Actions (CI trigger + runner), GitHub REST API (already used by coding-agent's own GitHubTool — the harness does not duplicate this, it calls into whatever the project under test already exposes).

---

## 2. Design Principles & Constraints

- **Scorers are dumb, the harness is smart.** A Scorer's only job is to answer "what happened on this one case" (`RawResult`). All statistics — mean, median, pass-rate, regression comparison — live in the harness, never duplicated per-project. This is the single most important constraint in this document; violating it (letting a Scorer compute its own pass-rate) is the exact failure mode that made coding-agent's original 4 metrics non-comparable to anything else.
- **Config-driven test cases, not code-driven.** Test cases and golden answers live in versioned YAML, not Python fixtures — so adding a test case is a data change, not a code change, and the config version travels with the run history it produced.
- **Backward-compatible by addition, not replacement.** New metrics are added alongside existing ones; a metric is never silently redefined out from under historical data. This directly implements the PRD decision to preserve coding-agent's original 4 metrics unchanged.
- **CI-only gating, CLI is observational.** Local runs are for iteration and never block on scores; only CI runs compare against a baseline and can fail a build. This keeps local dev friction near-zero.
- **No project-specific logic in harness core.** The harness core has zero knowledge of what a "task completion" or "search precision" means — that semantic knowledge lives entirely inside each project's Scorer. The harness only knows "here is a number, here is how to average numbers."
- **Fail loud, never fail silent.** A Scorer exception is captured as a distinct `error` state, never swallowed into a `fail` or skipped case — same philosophy as coding-agent's "loud failure path" design.

---

## 3. Component Breakdown

| Component | Responsibility | Interface | Technology |
|---|---|---|---|
| `evalctl` (CLI) | Entry point for local + CI invocation; parses args, drives Harness Core | `evalctl run <project> [--case ID] [--ci]`, `evalctl history <project>` | Python, `click` or `argparse` |
| Harness Core (Orchestrator) | Loads config, discovers registered Scorer, runs each case, hands raw results to Aggregator, hands aggregates to Report Writer | `run_project(project_name: str, ci_mode: bool) -> Report` | Python, single `RunState`-style object (mirrors coding-agent's `AgentOrchestrator` pattern — one owned state, no global mutables) |
| Scorer (ABC, per-project impl) | Domain-specific scoring of one test case at a time | `score_case(case: TestCase) -> RawResult` | Python `abc.ABC` subclass, one implementation per project (e.g., `CodingAgentScorer`) |
| Aggregator | Central, project-agnostic computation of mean/median/pass-rate/custom-declared aggregates from a list of `RawResult`s | `aggregate(results: list[RawResult], metric_specs: list[MetricSpec]) -> AggregateReport` | Python, pure functions, no I/O |
| Config Loader | Parses and validates `eval_config.yaml`, checks `config_version`, surfaces clear errors on malformed files | `load_config(path: Path) -> EvalConfig` | Python, `pyyaml` + schema validation (`pydantic`) |
| Report Writer | Serializes aggregate + raw results to JSON (machine-readable) and a human-readable console/summary format | `write_report(report: Report, path: Path) -> None` | Python, `json` stdlib |
| Run History Store | Persists past run reports; provides baseline lookup for CI regression comparison | `save_run(report: Report) -> None`, `get_baseline(project: str) -> Report \| None` | Flat JSON files under `eval_runs/<project>/` initially (see Open Question in PRD re: SQLite alternative) |
| CI Regression Gate | Compares new run's gated metrics against baseline, fails build on regression beyond threshold | `check_regression(new: Report, baseline: Report, thresholds: dict) -> GateResult` | Python, invoked only when `--ci` flag set |

**Maintainer:** Abdullah, solo project — no team ownership split needed.

---

## 4. Data Model / Schema

### `TestCase` (loaded from `eval_config.yaml`)
```json
{
  "id": "click-issue-123",
  "input": { "...": "project-specific input shape, opaque to harness core" },
  "golden": { "...": "project-specific expected output, opaque to harness core" },
  "metadata": { "issue_url": "...", "merged_commit_sha": "..." }
}
```

### `RawResult` (returned by a Scorer, per case)
```json
{
  "case_id": "click-issue-123",
  "status": "pass | fail | error",
  "metrics": {
    "task_completed": true,
    "search_precision": 0.5,
    "search_recall": 0.8,
    "loop_failed": false
  },
  "raw_output": { "...": "whatever the Scorer wants to keep for debugging, not aggregated" },
  "error_detail": null
}
```

### `EvalConfig`
```json
{
  "config_version": 1,
  "project": "coding-agent",
  "cases": ["...list of TestCase..."]
}
```

### `AggregateReport` (produced by Aggregator, project-agnostic shape)
```json
{
  "project": "coding-agent",
  "run_timestamp": "2026-08-01T12:00:00Z",
  "config_version": 1,
  "total_cases": 16,
  "pass_count": 1,
  "fail_count": 15,
  "error_count": 0,
  "pass_rate": 0.0625,
  "metrics": {
    "task_completion": { "mean": 0.0625, "gated": true },
    "search_precision": { "mean": 0.13, "gated": false },
    "search_recall": { "mean": 0.34, "gated": false },
    "loop_failure_rate": { "mean": 0.0, "gated": true }
  }
}
```

Database choice: none required for MVP — flat JSON files are sufficient at this scale (single-operator, low run volume). A `MetricSpec` type declares per-metric how to aggregate (mean vs. rate vs. custom) and whether it's CI-gated, resolving the open question in the PRD about which metrics gate CI (this is configured per-project, not hardcoded in harness core).

---

## 5. API Design

This is a CLI + library, not a networked service — there is no REST/HTTP API surface. The "API" here is the Python interface contract between components:

```python
class Scorer(ABC):
    @abstractmethod
    def score_case(self, case: TestCase) -> RawResult:
        """Score exactly one test case. Must not raise — catch internally
        and return a RawResult with status='error' and error_detail set."""
        ...
```

Versioning strategy: `config_version` in `eval_config.yaml` is bumped whenever the shape of test cases or golden answers changes for a project, so historical `RawResult`s can be correctly interpreted against the config version that produced them (critical for coding-agent's re-score, which must map cleanly to the original 16-issue set).

No authentication is needed — this runs locally or inside a trusted CI runner, not as an exposed service.

---

## 6. Data Flow

**Critical path: local eval run**
1. `evalctl run coding-agent` invoked.
2. Config Loader reads `coding-agent/eval_config.yaml`, validates against schema, returns `EvalConfig`.
3. Harness Core discovers the registered `CodingAgentScorer` for this project.
4. For each `TestCase` in the config: Harness Core calls `scorer.score_case(case)`, which internally invokes the coding-agent CLI/library on that case's input and compares against `golden`.
5. Each `RawResult` is collected.
6. Aggregator computes `AggregateReport` from all `RawResult`s using the project's declared `MetricSpec`s.
7. Report Writer serializes to JSON + prints human-readable summary.
8. Run History Store persists this run.

**Critical path: CI regression check**
1. Same steps 1–7 above, invoked with `--ci`.
2. Run History Store's `get_baseline()` fetches the last stored run for this project.
3. CI Regression Gate compares each gated metric in the new report against the baseline.
4. If any gated metric regresses beyond its threshold → `GateResult` is a failure → workflow exits non-zero.
5. If pass → new run is saved as the new baseline.

---

## 7. State Management Strategy

- **Harness Core:** single `RunState`-equivalent object per invocation, owned by the Orchestrator, no global mutable state — directly reusing the pattern already proven in coding-agent's `AgentOrchestrator`.
- **No frontend** — this has no UI, so no React Context/Redux/Zustand consideration applies.
- **Persistence layer (Run History Store):** stateless read/write against flat JSON files; no in-memory caching needed at this run volume.

---

## 8. Security Architecture

- No secrets in `eval_config.yaml` or committed run reports — same rule as coding-agent's Rules.md.
- Any API keys needed by a project's Scorer (e.g., Groq API key for an LLM-based Scorer) are read from environment variables, never hardcoded, never logged in reports (mirrors coding-agent's secret-redaction-at-capture-time practice).
- CI runner uses GitHub Actions secrets for any required credentials.
- No RBAC needed — single operator, no multi-user access model.
- Threat model is minimal: this is not internet-facing, has no user input surface beyond config files Abdullah himself writes and commits. Primary risk is accidental secret leakage into a committed report or config, mitigated by the rule above.

---

## 9. Deployment & Infrastructure

- **CI/CD:** GitHub Actions, one workflow per project under test (or a matrix workflow iterating over registered projects), invoking `evalctl run <project> --ci`.
- **Hosting:** none — this is not a deployed service, it's a CLI tool + library invoked by CI runners and local shells.
- **Environment strategy:** no dev/staging/prod split needed — a single environment (local or CI runner), since there's no live service to promote through environments.
- **Containerization:** optional; a Dockerfile may be added later if a project's Scorer has heavy/finicky dependencies, not required for MVP.

---

## 10. Error Handling & Resilience

- A Scorer must never let an exception escape `score_case()` uncaught — Scorer implementations are required to catch internally and return `status='error'` with `error_detail` populated. The harness enforces this at the boundary: if a Scorer does raise, the Harness Core catches it there as a last resort, logs it, and marks that one case as `error` rather than crashing the whole run.
- No retry logic in the harness itself — if a project's Scorer wants retries (e.g., re-running a flaky LLM-based agent), that's the Scorer's own internal responsibility, not the harness's.
- Malformed config → hard stop with a clear, specific error before any scoring begins (never a partial run against bad config).
- Logging: structured, includes `case_id` and `project` in every log line for traceability, mirrors coding-agent's `TraceLogger` pattern.

---

## 11. Testing Strategy

- **Unit tests:** Aggregator's stat computation (pure functions — easiest and most important to test exhaustively, since a bug here silently corrupts every project's numbers), Config Loader validation logic, CI Regression Gate threshold logic.
- **Integration tests:** a fake/mock Scorer exercising the full Harness Core → Aggregator → Report Writer path end-to-end.
- **Contract test:** a test that asserts any registered Scorer conforms to the `Scorer` ABC correctly (catches a project author forgetting to implement the interface correctly before it becomes a runtime surprise).
- **Regression test for the re-score itself:** a specific test asserting `CodingAgentScorer` run against the original 16-issue config reproduces the original Phase 3 numbers within the tolerance to be defined (PRD Open Question).
- Mocking policy: mock only external I/O (agent-under-test invocations in harness-core-level tests), never mock the Aggregator's own math.

---

## 12. Technical Risks & Mitigations

| Risk | Mitigation |
|---|---|
| Scorer accidentally computes its own aggregate stats, silently breaking cross-project comparability | Enforced by code review checklist (Rules.md) + a contract test that flags a `RawResult` containing suspicious pre-aggregated fields |
| Coding-agent re-score doesn't reproduce original Phase 3 numbers exactly | Explicit regression test comparing to original numbers within an agreed tolerance (PRD Open Question — needs Abdullah's answer before this test can be finalized) |
| Flaky LLM-based Scorers cause CI to fail on non-regressions (just run-to-run variance) | Regression thresholds are intentionally not zero-tolerance — a defined threshold (PRD Open Question) absorbs expected variance; if this proves insufficient, retry-and-average logic can be added inside the Scorer later |
| Config schema drifts silently across projects, breaking comparability | `config_version` field + schema validation on load catches structural drift immediately rather than at read-time confusion |
| Run History Store (flat JSON files) doesn't scale past a handful of projects | Explicitly deferred, not blocking — PRD Open Question flags SQLite as a fallback if flat files prove insufficient |

---

## 13. Migration Path / Backward Compatibility

- This is a new system, not replacing an existing one — but it does absorb coding-agent's existing ad-hoc Phase 3 scoring scripts.
- Migration step: coding-agent's original 16-issue test set and merged-fix ground truth must be reformatted into `eval_config.yaml` shape (a one-time data migration, not a code migration).
- The original ad-hoc scoring scripts are not deleted immediately — they remain as a reference/verification point until the harness-produced numbers are confirmed to match within tolerance, then can be archived.
