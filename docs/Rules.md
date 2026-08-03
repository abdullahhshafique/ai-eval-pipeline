# Rules.md — AI Evaluation Pipeline

Engineering standards for this repo. Same bar as [[coding-agent]] — this project scores that project, so it holds itself to at least the same rigor.

---

## 1. Coding Standards
- Python 3.11+.
- Formatting: `black`, default config.
- Linting: `ruff`, zero-warning policy — a PR with ruff warnings does not merge.
- Typing: `mypy --strict`, zero-warning policy. This is non-negotiable given how many places in this codebase pass opaque per-project data (`TestCase.input`, `RawResult.raw_output`) — strict typing at the boundaries is the main defense against a Scorer silently returning the wrong shape.
- Naming: `snake_case` for functions/variables, `PascalCase` for classes, `SCREAMING_SNAKE_CASE` for constants.
- Max function length: 40 lines (matches coding-agent).
- Class naming convention: project-specific Scorers follow `<Project>Scorer` (e.g., `CodingAgentScorer`), matching coding-agent's `<Domain>Tool` convention.

## 2. Commit & Branching Convention
- Conventional Commits (`feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `chore:`).
- Branch naming: `feature/<name>`, `fix/<name>`.
- No direct commits to `main`, even solo — matches coding-agent's rule exactly.

## 3. Documentation Standards
- Google-style docstrings on every public class and method (Scorer implementations, Harness Core, Aggregator).
- Inline comments only where the "why" isn't obvious from the code itself (e.g., why a specific tolerance was chosen) — not restating what the code does.
- Any deviation between a project's `MetricSpec` and coding-agent's original 4 metrics must be documented inline in that project's Scorer file, not just left implicit.

## 4. Dependency Management
- New packages must be justified — no frivolous additions.
- Exact version pinning in `pyproject.toml` / `requirements.txt` (no floating `^` or `~` ranges) for reproducibility of eval runs — a harness whose own dependency versions drift silently between runs undermines the "reproducibility" non-functional requirement in the PRD.
- License check before adding any new dependency (matches coding-agent's rule).

## 5. Error Handling Patterns
- Typed errors only — no bare `Exception` or raw external errors crossing a component boundary (Scorer → Harness Core, Harness Core → Report Writer), matching coding-agent's rule exactly.
- A Scorer must never let an exception propagate uncaught out of `score_case()` — it must catch internally and return `RawResult(status='error', error_detail=...)`. This is enforced by a contract test, not just convention (see Architecture.md §11).
- No silent `except: pass` anywhere in the codebase — matches coding-agent's rule exactly.
- `error` and `fail` are never conflated — an error means the Scorer itself broke; a fail means the agent under test produced a wrong-but-valid result. These must always be reported as separate counts.

## 6. Logging & Observability Rules
- Every log line includes `project` and `case_id` for traceability.
- No PII in logs (not expected to be relevant here, since inputs are code/test-case data, but the rule is stated for consistency with coding-agent).
- Secrets (API keys used by a project's Scorer) are redacted at capture time before any report or log is written — matches coding-agent's exact practice.
- Minimum log context on any error: project name, case ID, config version, exception type.

## 7. Testing Rules
- Aggregator functions require the highest test coverage in the repo — a bug here silently corrupts every downstream project's numbers, so this is treated as the most safety-critical code in the system.
- Test file naming: `test_<module>.py`, mirroring the module under test.
- Mocking policy: mock only external I/O (an agent-under-test's actual invocation); never mock the Aggregator's own arithmetic — if you're tempted to mock the stats computation, that's a sign the test is testing the wrong thing.
- A regression test asserting the coding-agent re-score reproduces original Phase 3 numbers within the agreed tolerance is required before the re-score is considered complete (tolerance value: see PRD Open Questions).

## 8. Accessibility Rules
- Not applicable — this project has no UI. See design.md for the explanation of why this section is intentionally thin.

## 9. Performance Rules
- No bundle size, lazy loading, or image optimization concerns — this is a CLI/CI tool, not a shipped frontend bundle.
- The one performance rule that does apply: harness overhead (everything except the agent-under-test's own execution time) should stay negligible — if the harness itself becomes the bottleneck in a run, that's a bug.

## 10. Security Rules
- Never store secrets in code or in `eval_config.yaml` — read from environment variables only.
- CI secrets managed via GitHub Actions secrets, never committed.
- No CORS policy needed — no HTTP surface.
- API key rotation for any Scorer-owned credentials (e.g., Groq) follows whatever rotation policy the underlying project (coding-agent) already has — this project does not introduce new credentials of its own beyond what a project's Scorer needs to invoke that project's agent.

## 11. AI Assistance Boundaries
Same pattern as coding-agent's Rules.md §11, applied to this repo:
- AI (Claude or otherwise) may suggest code but must not invent the shape of a project's `eval_config.yaml` or `Scorer` output beyond what's specified in Architecture.md — if a new project's data shape is ambiguous, flag it and ask, don't guess.
- AI must not modify PRD.md, Architecture.md, or Rules.md scope/decision sections without Abdullah's explicit confirmation — these encode decisions already made (e.g., "keep 4 metrics, don't replace") that should not silently drift.
- AI must not add auto-remediation, auto-merge-blocking beyond the defined regression gate, or any new CI-gating behavior without a separate explicit decision.
- Any Scorer implementation must always include error handling per §5 above — an AI-generated Scorer missing the try/catch-and-return-error contract is a bug, not a style nitpick.
- AI must not invent GitHub Actions API/workflow syntax it isn't confident about — flag uncertainty rather than guessing at YAML that might silently fail in CI.
- Diffs touching the Aggregator, the regression-gating threshold logic, or the coding-agent re-score's tolerance value require Abdullah's explicit review before merge — these are the three places where a quiet bug has the widest blast radius across every project's numbers.

## 12. Code Review Checklist
Every PR must verify:
- [ ] No Scorer computes its own mean/median/pass-rate (violates the central-aggregation rule)
- [ ] No secrets committed (config, code, or reports)
- [ ] `error` and `fail` states are not conflated anywhere
- [ ] New/changed metrics are additive, not silently replacing an existing metric's meaning
- [ ] mypy --strict and ruff pass with zero warnings
- [ ] Test coverage present for any new Aggregator logic
- [ ] `config_version` bumped if a project's `eval_config.yaml` shape changed

## 13. Environment-Specific Behaviour
- Local CLI runs: never regression-gated, always exit 0 on successful execution regardless of scores (per explicit PRD decision).
- CI runs (`--ci` flag): regression-gated against stored baseline; first-ever CI run for a project passes by default and establishes the baseline.
- No feature flags or mock-data modes needed at this scope — the harness's behavior is the same regardless of which project it's scoring; the only environment-conditional behavior is the CLI-vs-CI regression-gating split, which is explicit and intentional rather than a "flag" in the traditional sense.
