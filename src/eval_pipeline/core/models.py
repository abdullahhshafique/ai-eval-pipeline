"""Core data models for the evaluation harness.

These types are the contract described in Architecture.md §4 (Data Model /
Schema). Every project's Scorer is built against these shapes and nothing
else — a Scorer never invents its own result format.

The single most important rule encoded here (Architecture.md §2, "Design
Principles & Constraints"): a Scorer returns raw, per-case output only.
All aggregation — mean, median, pass-rate — happens centrally in the
Aggregator (see aggregator.py), never inside a Scorer. RawResult enforces
this at the type level: its `metrics` field is validated to reject field
names that look like a Scorer tried to pre-aggregate its own results.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Field-name patterns that indicate a Scorer is trying to smuggle
# pre-aggregated statistics into a per-case result. This is a deliberate,
# strict list — Rules.md §12 (Code Review Checklist) calls this out as the
# first thing every PR must verify, and this validator makes the violation
# impossible to land silently rather than relying on a reviewer to catch it.
_FORBIDDEN_METRIC_PATTERNS = (
    re.compile(r"^mean_", re.IGNORECASE),
    re.compile(r"^median_", re.IGNORECASE),
    re.compile(r"_rate$", re.IGNORECASE),
    re.compile(r"^pass_rate$", re.IGNORECASE),
    re.compile(r"^avg_", re.IGNORECASE),
    re.compile(r"^aggregate", re.IGNORECASE),
    re.compile(r"^total_", re.IGNORECASE),
)


def _looks_pre_aggregated(field_name: str) -> bool:
    """Return True if a metric field name looks like a Scorer tried to
    compute its own aggregate statistic instead of reporting a raw
    per-case value."""
    return any(pattern.search(field_name) for pattern in _FORBIDDEN_METRIC_PATTERNS)


class CaseStatus(StrEnum):
    """The three possible outcomes of scoring one test case.

    PASS and FAIL are both "the Scorer ran successfully and produced a
    verdict." ERROR means the Scorer itself broke while trying to score
    the case. Rules.md §5 is explicit that these must never be conflated:
    a fail is a signal about the agent under test; an error is a signal
    about the Scorer (or harness) being broken.
    """

    PASS = "pass"
    FAIL = "fail"
    ERROR = "error"


class TestCase(BaseModel):
    """One test case loaded from a project's eval_config.yaml.

    `input` and `golden` are intentionally typed as opaque dicts
    (Architecture.md §2: "No project-specific logic in harness core").
    The harness core never inspects their contents — only a project's
    own Scorer knows what shape they take.
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(
        ...,
        min_length=1,
        description="Unique case identifier within a project, e.g. 'click-issue-123'.",
    )
    input: dict[str, Any] = Field(
        ..., description="Project-specific input, opaque to the harness core."
    )
    golden: dict[str, Any] = Field(
        ..., description="Project-specific golden answer, opaque to the harness core."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional case metadata (e.g. issue_url, merged_commit_sha).",
    )


class RawResult(BaseModel):
    """The ONLY thing a Scorer is allowed to return (Architecture.md §5).

    `metrics` holds raw, unaggregated per-case values only — e.g. a single
    boolean for whether this one case's task completed, not a completion
    *rate* across many cases. The field-name validator below rejects
    values that look pre-aggregated, so a Scorer that tries to compute
    its own mean/rate fails loudly and immediately rather than silently
    producing numbers that can never be compared across projects.
    """

    model_config = ConfigDict(frozen=True)

    case_id: str = Field(..., min_length=1)
    status: CaseStatus
    metrics: dict[str, bool | int | float] = Field(
        default_factory=dict,
        description=(
            "Raw per-case metric values only, e.g. {'task_completed': True, "
            "'search_precision': 0.5}. Must never contain pre-aggregated "
            "statistics — see the field-name validator on this model."
        ),
    )
    raw_output: dict[str, Any] = Field(
        default_factory=dict,
        description="Free-form debug/trace data the Scorer keeps. Never aggregated.",
    )
    error_detail: str | None = Field(
        default=None,
        description="Set when status is ERROR; the exception that broke scoring.",
    )

    @field_validator("metrics")
    @classmethod
    def _reject_pre_aggregated_fields(
        cls, value: dict[str, bool | int | float]
    ) -> dict[str, bool | int | float]:
        offending = [key for key in value if _looks_pre_aggregated(key)]
        if offending:
            raise ValueError(
                "RawResult.metrics contains field(s) that look pre-aggregated: "
                f"{offending}. A Scorer must only return raw per-case values — "
                "all aggregation (mean/median/pass-rate) happens centrally in "
                "the Aggregator. See Architecture.md §2 and Rules.md §12."
            )
        return value

    @field_validator("error_detail")
    @classmethod
    def _error_detail_required_iff_error_status(
        cls, value: str | None, info: Any
    ) -> str | None:
        status = info.data.get("status")
        if status == CaseStatus.ERROR and not value:
            raise ValueError(
                "error_detail must be set when status is ERROR (Rules.md §5: "
                "error and fail must never be conflated, and an error result "
                "must always carry an explanation)."
            )
        if status != CaseStatus.ERROR and value:
            raise ValueError("error_detail must only be set when status is ERROR.")
        return value


class AggregationKind(StrEnum):
    """How the Aggregator should reduce a metric's raw per-case values
    into a single project-level number.

    MEAN and MEDIAN apply to numeric metrics (e.g. search_precision).
    RATE applies to boolean metrics, computing the fraction of cases
    where the value was True (e.g. task_completed as a rate across
    16 cases, loop_failed aggregated to a failure rate).
    """

    MEAN = "mean"
    MEDIAN = "median"
    RATE = "rate"


class MetricDirection(StrEnum):
    """Which way is "better" for a metric — needed by the CI regression
    gate (Phase 3) to know whether a change is an improvement or a
    regression.

    HIGHER_BETTER is the default and correct for the common case
    (precision, recall, task completion). LOWER_BETTER exists for
    failure-rate-style metrics such as `loop_failed` aggregated to a rate:
    if that value goes UP, the project got worse, and the gate must read
    the change in the opposite direction.
    """

    HIGHER_BETTER = "higher_better"
    LOWER_BETTER = "lower_better"


class MetricSpec(BaseModel):
    """Declares, per metric, how a project wants it aggregated and
    whether it gates CI regression checks.

    This lives in the harness core but is populated per-project (e.g.
    CodingAgentScorer declares its 4 MetricSpecs) — it's how the
    Aggregator stays project-agnostic (Architecture.md §2) while still
    letting each project control its own aggregation semantics and
    which of its metrics are CI-gated (PRD §10 Open Questions).
    """

    model_config = ConfigDict(frozen=True)

    name: str = Field(..., min_length=1)
    kind: AggregationKind
    gated: bool = Field(
        default=False,
        description="If True, a regression on this metric fails CI (CI only).",
    )
    direction: MetricDirection = Field(
        default=MetricDirection.HIGHER_BETTER,
        description=(
            "Which way is 'better' when this metric changes run-over-run. "
            "The CI regression gate reads this to decide whether a change "
            "is a regression. Default HIGHER_BETTER; use LOWER_BETTER for "
            "failure-rate metrics (e.g. loop_failed aggregated to a rate), "
            "where an increase is a regression."
        ),
    )


class EvalConfig(BaseModel):
    """The full contents of a project's eval_config.yaml."""

    model_config = ConfigDict(frozen=True)

    config_version: int = Field(
        ..., ge=1, description="Bumped when this project's test-case shape changes."
    )
    project: str = Field(..., min_length=1)
    scorer: str = Field(
        ...,
        min_length=1,
        description=(
            "Import path to this project's Scorer, as 'pkg.module:ClassName'. "
            "This is how a project registers its Scorer with the harness "
            "(PRD §8, step 3) — declaring it here rather than in a central "
            "in-repo registry is what lets Projects 3-13 live in their own "
            "repos without the harness needing to import them first."
        ),
    )
    cases: list[TestCase] = Field(
        ..., min_length=1, description="Must be non-empty (PRD §6 error states)."
    )

    @field_validator("scorer")
    @classmethod
    def _scorer_path_is_well_formed(cls, value: str) -> str:
        """Reject a malformed import path at config-load time.

        Catching a typo here means the error names the config file (PRD §6:
        "clear error naming the file"), rather than surfacing much later as
        an import failure from inside the run.
        """
        module_part, separator, attribute_part = value.partition(":")
        if not separator or not module_part.strip() or not attribute_part.strip():
            raise ValueError(
                f"scorer must be of the form 'pkg.module:ClassName', got {value!r}"
            )
        return value

    @field_validator("cases")
    @classmethod
    def _unique_case_ids(cls, value: list[TestCase]) -> list[TestCase]:
        seen: set[str] = set()
        duplicates: set[str] = set()
        for case in value:
            if case.id in seen:
                duplicates.add(case.id)
            seen.add(case.id)
        if duplicates:
            raise ValueError(
                f"Duplicate test case id(s) in config: {sorted(duplicates)}"
            )
        return value


class MetricAggregate(BaseModel):
    """One metric's aggregated value, whether it's CI-gated, and which
    direction counts as an improvement (read by the Phase 3 gate)."""

    model_config = ConfigDict(frozen=True)

    value: float
    kind: AggregationKind
    gated: bool
    direction: MetricDirection = MetricDirection.HIGHER_BETTER


class AggregateReport(BaseModel):
    """The project-agnostic output of a full run, produced by the
    Aggregator from a list of RawResults (Architecture.md §4).

    This shape is identical regardless of which project produced it —
    that uniformity is the entire point of centralizing aggregation
    (PRD §2 KPIs: "every project's report includes the same top-level
    fields regardless of domain").
    """

    model_config = ConfigDict(frozen=True)

    project: str
    run_timestamp: datetime
    config_version: int
    total_cases: int = Field(..., ge=0)
    pass_count: int = Field(..., ge=0)
    fail_count: int = Field(..., ge=0)
    error_count: int = Field(..., ge=0)
    pass_rate: float = Field(..., ge=0.0, le=1.0)
    metrics: dict[str, MetricAggregate] = Field(default_factory=dict)


class RunRecord(BaseModel):
    """One complete run: the aggregate plus the raw per-case results
    that produced it.

    The aggregate alone answers "how did the project do"; the raw
    results answer "which specific cases failed, and why" (PRD §3, P1).
    Both are needed, so they travel together — this is what the Harness
    Core returns, what the Report Writer serializes, and what the Run
    History Store persists.

    Keeping the raw results attached is also what makes a stored report
    debuggable after the fact: `RawResult.raw_output` exists precisely so
    a Scorer can leave behind whatever it needed to explain itself, and
    dropping it at write time would waste that.
    """

    model_config = ConfigDict(frozen=True)

    aggregate: AggregateReport
    results: list[RawResult] = Field(default_factory=list)
