"""Payoff evaluation engine uniting definitions, contexts, partial/symbolic/scenario backends, and tracing (Section 34)."""

from __future__ import annotations

from .base import (
    PayoffEvaluatorProtocol,
    build_payoff_reference,
    core_result_to_structured,
    expression_value_to_structured,
    payoff_fingerprint_of,
)
from .caching import EvaluationCache, EvaluationCacheKey
from .context_resolution import (
    ResolvedEvaluationContext,
    compute_context_fingerprint,
    resolve_evaluation_context,
)
from .dependency_resolution import ResolvedDependencies, resolve_evaluation_dependencies
from .dispatcher import select_evaluation_backend
from .engine import (
    PayoffEvaluationEngine,
    evaluate,
    evaluate_composite,
    evaluate_conditional,
    evaluate_many,
    evaluate_path,
    evaluate_periodic,
    evaluate_scenario,
    evaluate_scenarios,
    evaluate_stateful,
    evaluate_symbolically,
    evaluate_terminal,
    get_evaluation_trace,
    get_missing_inputs,
    get_required_inputs,
    partially_evaluate,
    validate_evaluation_context,
)
from .error_policy import EvaluationErrorPolicy, EvaluationErrorRecord
from .evaluator import PayoffEvaluator
from .partial import fold_partial_additive_constants
from .replay import evaluate_replay
from .requirement_resolution import resolve_input_requirements
from .scalar import evaluate_scalar
from .symbolic import render_expression_symbolic
from .tracing import EvaluationTraceRecord, EvaluationTracer, TraceStageEntry
from .types import (
    BatchEvaluationResult,
    EvaluationAdjustmentSpec,
    EvaluationBackendKind,
    EvaluationOptions,
    EvaluationOutcome,
    InputRequirementSummary,
)
from .validation import EvaluationValidationIssue, EvaluationValidationReport

__all__ = (
    "EvaluationErrorPolicy",
    "EvaluationErrorRecord",
    "EvaluationBackendKind",
    "EvaluationAdjustmentSpec",
    "EvaluationOptions",
    "InputRequirementSummary",
    "EvaluationOutcome",
    "BatchEvaluationResult",
    "TraceStageEntry",
    "EvaluationTraceRecord",
    "EvaluationTracer",
    "get_evaluation_trace",
    "EvaluationCacheKey",
    "EvaluationCache",
    "ResolvedEvaluationContext",
    "compute_context_fingerprint",
    "resolve_evaluation_context",
    "get_required_inputs",
    "get_missing_inputs",
    "resolve_input_requirements",
    "ResolvedDependencies",
    "resolve_evaluation_dependencies",
    "EvaluationValidationIssue",
    "EvaluationValidationReport",
    "validate_evaluation_context",
    "select_evaluation_backend",
    "PayoffEvaluatorProtocol",
    "build_payoff_reference",
    "payoff_fingerprint_of",
    "core_result_to_structured",
    "expression_value_to_structured",
    "evaluate_scalar",
    "evaluate_terminal",
    "evaluate_periodic",
    "evaluate_path",
    "evaluate_stateful",
    "evaluate_conditional",
    "evaluate_composite",
    "fold_partial_additive_constants",
    "partially_evaluate",
    "render_expression_symbolic",
    "evaluate_symbolically",
    "evaluate_scenario",
    "evaluate_scenarios",
    "evaluate_replay",
    "PayoffEvaluator",
    "PayoffEvaluationEngine",
    "evaluate",
    "evaluate_many",
)
