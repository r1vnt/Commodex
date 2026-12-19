"""Primary ``PayoffEvaluationEngine`` and all 16 Section 34.3 public evaluation functions."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from ..results.scenario import ScenarioResultSet
from ..state_dependent.state import PayoffStateRecord
from ..state_dependent.transitions import StepInput
from .base import payoff_fingerprint_of
from .caching import EvaluationCache, EvaluationCacheKey
from .composite import evaluate_composite as _evaluate_composite
from .conditional import evaluate_conditional as _evaluate_conditional
from .context_resolution import resolve_evaluation_context
from .dispatcher import select_evaluation_backend
from .error_policy import EvaluationErrorPolicy, EvaluationErrorRecord
from .evaluator import PayoffEvaluator
from .partial import partially_evaluate as _partially_evaluate
from .path import evaluate_path as _evaluate_path
from .periodic import evaluate_periodic as _evaluate_periodic
from .requirement_resolution import get_missing_inputs, get_required_inputs
from .scenario import evaluate_scenario as _evaluate_scenario
from .scenario import evaluate_scenarios as _evaluate_scenarios
from .stateful import evaluate_stateful as _evaluate_stateful
from .symbolic import evaluate_symbolically as _evaluate_symbolically
from .terminal import evaluate_terminal as _evaluate_terminal
from .tracing import get_evaluation_trace
from .types import (
    BatchEvaluationResult,
    EvaluationBackendKind,
    EvaluationOptions,
    EvaluationOutcome,
)
from .validation import validate_evaluation_context

__all__ = (
    "PayoffEvaluationEngine",
    "evaluate",
    "evaluate_many",
    "evaluate_terminal",
    "evaluate_periodic",
    "evaluate_path",
    "evaluate_stateful",
    "evaluate_composite",
    "evaluate_conditional",
    "partially_evaluate",
    "evaluate_symbolically",
    "evaluate_scenario",
    "evaluate_scenarios",
    "get_required_inputs",
    "get_missing_inputs",
    "validate_evaluation_context",
    "get_evaluation_trace",
)


class PayoffEvaluationEngine:
    """High-level evaluation engine unifying dispatch, tracing, error policies, caching, and batch runs (Section 34)."""

    def __init__(
        self,
        *,
        default_options: EvaluationOptions | None = None,
        cache: EvaluationCache | None = None,
        registry: Any = None,
    ) -> None:
        self._default_options = default_options or EvaluationOptions()
        self._cache = cache if cache is not None else EvaluationCache()
        self._evaluator = PayoffEvaluator(registry=registry)

    @property
    def cache(self) -> EvaluationCache:
        return self._cache

    def evaluate(
        self,
        payoff: Any,
        context: Any = None,
        *,
        options: EvaluationOptions | None = None,
    ) -> EvaluationOutcome:
        opts = options or self._default_options
        if opts.enable_caching:
            rc = resolve_evaluation_context(context)
            backend = select_evaluation_backend(payoff, evaluation_mode=rc.evaluation_mode, options=opts)
            key = EvaluationCacheKey(
                payoff_fingerprint=payoff_fingerprint_of(payoff),
                context_fingerprint=rc.context_fingerprint,
                backend=backend.value,
                options_fingerprint=repr(opts.adjustments),
            )
            cached = self._cache.get(key)
            if cached is not None:
                return cached
            outcome = self._evaluator.evaluate(payoff, context, options=opts)
            if outcome.error is None:
                self._cache.put(key, outcome)
            return outcome
        return self._evaluator.evaluate(payoff, context, options=opts)

    def evaluate_many(
        self,
        payoffs: Sequence[Any],
        context: Any = None,
        *,
        options: EvaluationOptions | None = None,
    ) -> BatchEvaluationResult:
        opts = options or self._default_options
        outcomes: list[EvaluationOutcome] = []
        errors: list[EvaluationErrorRecord] = []
        for p in payoffs:
            if opts.error_policy is EvaluationErrorPolicy.COLLECT_AND_CONTINUE:
                sub_opts = replace(opts, error_policy=EvaluationErrorPolicy.RETURN_ERROR_RESULT)
                out = self.evaluate(p, context, options=sub_opts)
                outcomes.append(out)
                if out.error is not None:
                    errors.append(out.error)
            else:
                out = self.evaluate(p, context, options=opts)
                outcomes.append(out)
                if out.error is not None:
                    errors.append(out.error)
        return BatchEvaluationResult(outcomes=tuple(outcomes), errors=tuple(errors))


_DEFAULT_ENGINE = PayoffEvaluationEngine()


def evaluate(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    """Evaluate any Commodex payoff or expression through the 7-stage Section 34.2 pipeline (Section 34.3)."""
    return _DEFAULT_ENGINE.evaluate(payoff, context, options=options)


def evaluate_many(
    payoffs: Sequence[Any],
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> BatchEvaluationResult:
    """Evaluate a sequence of payoffs under ``context`` respecting ``options.error_policy`` (Section 34.3)."""
    return _DEFAULT_ENGINE.evaluate_many(payoffs, context, options=options)


def evaluate_terminal(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    opts = replace(options or EvaluationOptions(), backend_override=EvaluationBackendKind.TERMINAL)
    return _DEFAULT_ENGINE.evaluate(payoff, context, options=opts)


def evaluate_periodic(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    opts = replace(options or EvaluationOptions(), backend_override=EvaluationBackendKind.PERIODIC)
    return _DEFAULT_ENGINE.evaluate(payoff, context, options=opts)


def evaluate_path(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    opts = replace(options or EvaluationOptions(), backend_override=EvaluationBackendKind.PATH)
    return _DEFAULT_ENGINE.evaluate(payoff, context, options=opts)


def evaluate_stateful(
    payoff: Any,
    context: Any = None,
    *,
    initial_state: PayoffStateRecord | None = None,
    step_inputs: Sequence[StepInput] | None = None,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    if initial_state is not None and step_inputs is not None:
        return _evaluate_stateful(
            payoff,
            context,
            initial_state=initial_state,
            step_inputs=step_inputs,
            options=options,
        )
    opts = replace(options or EvaluationOptions(), backend_override=EvaluationBackendKind.STATEFUL)
    return _DEFAULT_ENGINE.evaluate(payoff, context, options=opts)


def evaluate_composite(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    opts = replace(options or EvaluationOptions(), backend_override=EvaluationBackendKind.COMPOSITE)
    return _DEFAULT_ENGINE.evaluate(payoff, context, options=opts)


def evaluate_conditional(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    opts = replace(options or EvaluationOptions(), backend_override=EvaluationBackendKind.CONDITIONAL)
    return _DEFAULT_ENGINE.evaluate(payoff, context, options=opts)


def partially_evaluate(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    opts = replace(options or EvaluationOptions(), backend_override=EvaluationBackendKind.PARTIAL)
    return _DEFAULT_ENGINE.evaluate(payoff, context, options=opts)


def evaluate_symbolically(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    opts = replace(options or EvaluationOptions(), backend_override=EvaluationBackendKind.SYMBOLIC)
    return _DEFAULT_ENGINE.evaluate(payoff, context, options=opts)


def evaluate_scenario(
    payoff: Any,
    scenario_context: Any,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    return _evaluate_scenario(payoff, scenario_context, options=options)


def evaluate_scenarios(
    payoff: Any,
    scenarios: Mapping[str, Any] | Sequence[tuple[str, Any]],
    *,
    set_id: str = "scenario_set",
    options: EvaluationOptions | None = None,
) -> ScenarioResultSet:
    return _evaluate_scenarios(payoff, scenarios, set_id=set_id, options=options)
