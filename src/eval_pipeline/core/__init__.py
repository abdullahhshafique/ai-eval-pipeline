"""Phase 0 core contract: the pieces every later phase and every
project's Scorer builds on top of.

Public API:
    - Scorer: the abstract base class every project subclasses.
    - TestCase, RawResult, EvalConfig, MetricSpec, AggregateReport,
      MetricAggregate, CaseStatus, AggregationKind: the shared data
      models (Architecture.md §4).
    - aggregate(): the central, project-agnostic statistics function
      (Architecture.md §2-3).
    - load_config(): parses and validates a project's eval_config.yaml.
    - ConfigError, EmptyResultSetError: the error types callers should
      expect and handle.
"""

from eval_pipeline.core.aggregator import EmptyResultSetError, aggregate
from eval_pipeline.core.config_loader import ConfigError, load_config
from eval_pipeline.core.models import (
    AggregateReport,
    AggregationKind,
    CaseStatus,
    EvalConfig,
    MetricAggregate,
    MetricDirection,
    MetricSpec,
    RawResult,
    TestCase,
)
from eval_pipeline.core.scorer import Scorer

__all__ = [
    "AggregateReport",
    "AggregationKind",
    "CaseStatus",
    "ConfigError",
    "EmptyResultSetError",
    "EvalConfig",
    "MetricAggregate",
    "MetricDirection",
    "MetricSpec",
    "RawResult",
    "Scorer",
    "TestCase",
    "aggregate",
    "load_config",
]
