"""Project-specific Scorer implementations.

Each project of the agentic-software-house track implements one Scorer
subclass against the contract in eval_pipeline.core.scorer. This subpackage
holds two worked examples: CodingAgentScorer (Project 1, retrofitted in
Phase 2) and TraceAgentScorer (a synthetic trace-ordering example built in
Phase 4 to prove the contract generalizes beyond diff-matching).
"""

from eval_pipeline.scorers.coding_agent import CodingAgentScorer
from eval_pipeline.scorers.trace_agent import TraceAgentScorer

__all__ = ["CodingAgentScorer", "TraceAgentScorer"]
