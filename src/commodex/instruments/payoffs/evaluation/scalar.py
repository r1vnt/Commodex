"""Scalar payoff evaluation backend (Section 34.1)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..enums import EvaluationStatus
from ..expressions.base import ExpressionNode
from ..expressions.evaluation import ExpressionEvaluationStatus, partially_evaluate_expression
from ..types import PayoffDefinition
from .base import core_result_to_structured, expression_value_to_structured
from .context_resolution import resolve_evaluation_context
from .types import EvaluationBackendKind, EvaluationOptions, EvaluationOutcome

__all__ = ("evaluate_scalar",)


def evaluate_scalar(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
    function_registry=None,
) -> EvaluationOutcome:
    """Evaluate a scalar payoff or expression node deterministically."""
    rc = resolve_evaluation_context(context)
    pid = str(getattr(payoff, "payoff_id", type(payoff).__name__))

    expr: ExpressionNode | None = None
    if isinstance(payoff, ExpressionNode):
        expr = payoff
    elif isinstance(payoff, PayoffDefinition) and payoff.expression is not None and isinstance(payoff.expression.root, ExpressionNode):
        expr = payoff.expression.root

    if expr is not None:
        configured = payoff.parameters if isinstance(payoff, PayoffDefinition) else {}
        if isinstance(rc.raw_context, Mapping):
            ev = partially_evaluate_expression(
                expr,
                observations=rc.raw_context,
                parameters={**rc.raw_context, **configured},
                function_registry=function_registry,
                variables=rc.raw_context,
            )
        else:
            ev = partially_evaluate_expression(expr, context=rc.raw_context, parameters=configured,
                                               function_registry=function_registry)
        st = (
            EvaluationStatus.COMPLETE
            if ev.status is ExpressionEvaluationStatus.EVALUATED
            else (EvaluationStatus.PARTIAL if ev.status is ExpressionEvaluationStatus.PARTIAL else EvaluationStatus.UNRESOLVED)
        )
        ccy = payoff.currency if isinstance(payoff, PayoffDefinition) else None
        structured = expression_value_to_structured(
            payoff,
            ev.value,
            status=st,
            evaluation_mode=rc.evaluation_mode,
            unresolved=ev.unresolved_dependencies,
            currency=ccy,
            state_before=rc.state_before,
            context_fingerprint=rc.context_fingerprint,
        )
        return EvaluationOutcome(
            payoff_id=pid,
            backend=EvaluationBackendKind.SCALAR,
            result=structured,
            residual_expression=ev.residual,
        )

    if isinstance(payoff, PayoffDefinition):
        raise ValueError("Definition requires an executable AST or an explicitly bound trusted implementation")
    core = payoff.evaluate(rc.raw_context)
    structured = core_result_to_structured(
        payoff,
        core,
        evaluation_mode=rc.evaluation_mode,
        state_before=rc.state_before,
        context_fingerprint=rc.context_fingerprint,
    )
    return EvaluationOutcome(
        payoff_id=pid,
        backend=EvaluationBackendKind.SCALAR,
        result=structured,
        core_result=core,
    )
