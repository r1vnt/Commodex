"""Ahead-of-time validation, inference, fingerprinting, and compilation of payoff expressions (Section 6.5)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..primitives.types import BooleanValue, DimensionalValue
from .base import ExpressionLimits, ExpressionNode
from .evaluation import evaluate_expression, partially_evaluate_expression
from .fingerprinting import fingerprint_expression
from .functions import DEFAULT_FUNCTION_REGISTRY, FunctionRegistry
from .types import CompiledExpression, ExpressionEvaluationResult
from .validation import validate_expression

__all__ = ("compile_expression",)


def compile_expression(
    expr: ExpressionNode,
    *,
    limits: ExpressionLimits | None = None,
    function_registry: FunctionRegistry | None = None,
    reference_registry: Mapping[str, ExpressionNode] | None = None,
    variable_units: Mapping[str, str] | None = None,
    observable_units: Mapping[str, str] | None = None,
    parameter_units: Mapping[str, str] | None = None,
    state_units: Mapping[str, str] | None = None,
) -> CompiledExpression:
    """Validate, infer types & dimensions, fingerprint, and compile ``expr`` into an immutable :class:`CompiledExpression`."""
    lim = limits or ExpressionLimits()
    fn_reg = function_registry or DEFAULT_FUNCTION_REGISTRY
    ref_reg = dict(reference_registry or {})

    report = validate_expression(
        expr,
        limits=lim,
        function_registry=fn_reg,
        reference_registry=ref_reg,
        variable_units=variable_units,
        observable_units=observable_units,
        parameter_units=parameter_units,
        state_units=state_units,
        raise_on_error=True,
    )
    fp = fingerprint_expression(expr)

    def _eval(context: Any = None, **kwargs: Any) -> DimensionalValue | BooleanValue:
        kwargs.setdefault("function_registry", fn_reg)
        kwargs.setdefault("reference_registry", ref_reg)
        kwargs.setdefault("limits", lim)
        return evaluate_expression(expr, context, **kwargs)

    def _partial_eval(context: Any = None, **kwargs: Any) -> ExpressionEvaluationResult:
        kwargs.setdefault("function_registry", fn_reg)
        kwargs.setdefault("reference_registry", ref_reg)
        kwargs.setdefault("limits", lim)
        return partially_evaluate_expression(expr, context, **kwargs)

    return CompiledExpression(
        expression=expr,
        fingerprint=fp,
        inferred_type=report.inferred_type,
        inferred_unit=report.inferred_unit,
        dependencies=report.dependencies,
        limits=lim,
        _evaluator=_eval,
        _partial_evaluator=_partial_eval,
    )
