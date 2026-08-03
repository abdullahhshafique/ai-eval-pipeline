# Onboarding a New Project

Read this cold and you'll be able to add a new project to the harness without
referencing Phases.md or Architecture.md for anything beyond the contract.
It builds a complete, runnable example — a trace-matching project, *not*
diff-matching — in three files.

**The one rule to internalize first:** your Scorer returns *raw, per-case*
results. It never computes a mean, a rate, or a pass-rate. The harness's
Aggregator does that centrally, so every project's numbers are comparable.
`RawResult` will *reject* your metrics if you name them like a statistic
(`mean_*`, `*_rate`, `pass_rate`, ...) — name them for the per-case fact
(`steps_exact`, `order_inversions`, `task_completed`).

---

## Step 1 — the config (`eval_config.yaml`)

Declarative test cases + golden answers. Opaque `input`/`golden` dicts — only
your Scorer knows their shape. The `scorer` string points at your class.

```yaml
# my_project/eval_config.yaml
config_version: 1            # bump when this shape changes
project: trace-agent-demo
scorer: "eval_pipeline.scorers.trace_agent:TraceAgentScorer"  # pkg.mod:Class
cases:
  - id: exact-trace
    input:
      task: "Summarize the quarterly report"
    golden:
      expected_steps: ["search", "plan", "act", "verify", "report"]
      actual_trace:   ["search", "plan", "act", "verify", "report"]
    metadata:
      note: "perfectly ordered"
```

Fields validated on load: `config_version` ≥ 1, non-empty `project`, a
well-formed `scorer` path, a **non-empty** `cases` list, and **unique** case
ids. Malformed config → a clear error naming the file and field, never a
stack trace.

## Step 2 — the Scorer

Subclass `Scorer`, implement `score_case()` and the `metric_specs` property.
`score_case()` receives one `TestCase` and returns a `RawResult`.

```python
# eval_pipeline/scorers/trace_agent.py  (abridged)
class TraceAgentScorer(Scorer):
    @property
    def metric_specs(self) -> list[MetricSpec]:
        return [
            MetricSpec(name="steps_exact", kind=AggregationKind.RATE, gated=True),
            MetricSpec(name="order_inversions", kind=AggregationKind.MEAN,
                       gated=True, direction=MetricDirection.LOWER_BETTER),
            # informational (gated=False, higher-is-better default)
            MetricSpec(name="extra_steps", kind=AggregationKind.MEAN),
        ]

    def score_case(self, case: TestCase) -> RawResult:
        try:
            expected = case.golden["expected_steps"]
            actual = case.golden["actual_trace"]
        except KeyError as exc:
            # A scoring problem is status=ERROR, never an uncaught exception.
            return RawResult(case_id=case.id, status=CaseStatus.ERROR,
                             error_detail=f"missing golden field: {exc}")

        return RawResult(
            case_id=case.id,
            status=CaseStatus.PASS if list(actual) == list(expected) else CaseStatus.FAIL,
            metrics={
                "steps_exact": list(actual) == list(expected),
                "order_inversions": _count_inversions(expected, actual),
                "extra_steps": sum(1 for s in actual if s not in expected),
            },
            raw_output={"expected_steps": expected, "actual_trace": actual},
        )
```

The contract, in checklist form:

- [ ] Return **raw** per-case values in `metrics` (no aggregates — the
      validator rejects them).
- [ ] `status` is one of PASS / FAIL / ERROR. **ERROR means your Scorer
      broke**, FAIL means the agent under test produced a wrong-but-valid
      answer. Never conflate the two; an ERROR must carry `error_detail`.
- [ ] Callers invoke `run_case()` (the safety wrapper), never `score_case()`
      directly.
- [ ] Each `MetricSpec` declares: `name` (matches a metrics key), `kind`
      (mean / median / rate), `gated` (does it fail CI?), and `direction`
      (`HIGHER_BETTER` default, `LOWER_BETTER` for failure rates).

## Step 3 — run it

```bash
evalctl run --config my_project/eval_config.yaml     # local, always exit 0
evalctl history --config my_project/eval_config.yaml # past runs
evalctl run --config my_project/eval_config.yaml --ci  # gate vs. baseline
```

Full run → summary + JSON report + history entry. Single case →
`--case <id> --out PATH` (debug; not persisted). CI wiring and the baseline
mechanics: [`docs/ci.md`](ci.md).

## Why this proves the contract is "broad"

CodingAgentScorer scores *files found / patches* (diff-matching);
TraceAgentScorer scores an **ordered multi-step trace** (plan-order
matching). Different input shape, different golden shape, different metric
semantics (including a LOWER_BETTER failure-rate metric), different pass
criteria — and both flow through the identical `evalctl run` → Aggregator →
report → CI-gate pipeline with zero harness changes. That is the
generalization Phase 4 set out to prove.

## Common pitfalls

| mistake | what happens |
|---|---|
| returning `{ "pass_rate": ... }` from a Scorer | `RawResult` validator raises — pre-aggregated names are rejected at the type level |
| letting `score_case()` raise | `run_case()` converts it to a well-formed ERROR result; the run continues |
| marking a fail as an error (or vice-versa) | report misleads; keep ERROR = "scorer broke", FAIL = "agent was wrong" |
| gating a `*_failed` metric without `LOWER_BETTER` | CI reads an *increase* as improvement — set `direction=LOWER_BETTER` |
| forgetting `--save-baseline` on a deliberate change | every subsequent CI run fails against the old baseline until you re-pin |
