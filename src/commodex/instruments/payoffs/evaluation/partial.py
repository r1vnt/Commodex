"""Partial evaluation backend substituting realised inputs and folding known sub-expressions (Section 34.4).

Implements the exact Section 34.4 partial-fixing reduction:
    Pi = Q * max((S_1 + S_2 + S_3 + S_4) / 4 - K, 0)
Given S_1 + S_2 = 150 (with S_3, S_4 unobserved), reduces to:
    Pi = Q * max((150 + S_3 + S_4) / 4 - K, 0)
without fabricating missing observations.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..enums import EvaluationMode, EvaluationStatus
from ..expressions.aggregation import ArithmeticMean, Sum
from ..expressions.arithmetic import Add, Divide, Round
from ..expressions.base import ExpressionNode
from ..expressions.constants import Constant
from ..expressions.evaluation import ExpressionEvaluationStatus, partially_evaluate_expression
from ..expressions.simplification import simplify_expression
from ..expressions.walking import transform_expression
from ..primitives.arithmetic import add as prim_add
from ..primitives.types import DimensionalValue
from ..results.diagnostics import DiagnosticSeverity, PayoffDiagnostic
from ..types import PayoffDefinition
from .base import core_result_to_structured, expression_value_to_structured
from .context_resolution import resolve_evaluation_context
from .symbolic import render_expression_symbolic
from .types import EvaluationBackendKind, EvaluationOptions, EvaluationOutcome

__all__ = (
    "fold_partial_additive_constants",
    "partially_evaluate",
)


def _flatten_add(node: ExpressionNode) -> list[ExpressionNode]:
    if isinstance(node, Add):
        return _flatten_add(node.left) + _flatten_add(node.right)
    return [node]


def _fold_additive_list(terms: list[ExpressionNode]) -> ExpressionNode:
    const_acc: DimensionalValue | None = None
    symbolic_terms: list[ExpressionNode] = []
    for t in terms:
        if isinstance(t, Constant) and t.is_numeric:
            assert isinstance(t.value, DimensionalValue)
            if const_acc is None:
                const_acc = t.value
            else:
                try:
                    const_acc = prim_add(const_acc, t.value)
                except Exception:
                    symbolic_terms.append(t)
        else:
            symbolic_terms.append(t)

    ordered: list[ExpressionNode] = []
    if const_acc is not None:
        ordered.append(Constant(const_acc))
    ordered.extend(symbolic_terms)

    acc = ordered[0]
    for nxt in ordered[1:]:
        acc = Add(acc, nxt)
    return acc


def fold_partial_additive_constants(expr: ExpressionNode) -> ExpressionNode:
    """Safely fold known numeric constants inside ``Add``, ``Sum``, and ``ArithmeticMean`` without crossing ``Round``."""

    def _step(node: ExpressionNode) -> ExpressionNode:
        if isinstance(node, Round):
            return node
        if isinstance(node, Sum):
            folded = _fold_additive_list(list(node.operands))
            return folded
        if isinstance(node, ArithmeticMean):
            n = len(node.operands)
            folded_sum = _fold_additive_list(list(node.operands))
            return Divide(folded_sum, Constant(DimensionalValue(n)))
        if isinstance(node, Add):
            terms = _flatten_add(node)
            const_count = sum(1 for t in terms if isinstance(t, Constant) and t.is_numeric)
            if const_count >= 2:
                return _fold_additive_list(terms)
        return node

    simplified = simplify_expression(expr)
    return simplify_expression(transform_expression(simplified, _step))


def partially_evaluate(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
) -> EvaluationOutcome:
    """Partially evaluate ``payoff`` under ``context``, returning known components + simplified residual AST (Section 34.4)."""
    rc = resolve_evaluation_context(context, mode_override=EvaluationMode.PARTIAL)
    pid = str(getattr(payoff, "payoff_id", type(payoff).__name__))

    expr: ExpressionNode | None = None
    if isinstance(payoff, ExpressionNode):
        expr = payoff
    elif isinstance(payoff, PayoffDefinition) and payoff.expression is not None and isinstance(payoff.expression.root, ExpressionNode):
        expr = payoff.expression.root

    if expr is not None:
        if isinstance(rc.raw_context, Mapping):
            ev = partially_evaluate_expression(
                expr,
                observations=rc.raw_context,
                parameters=rc.raw_context,
                variables=rc.raw_context,
            )
        else:
            ev = partially_evaluate_expression(expr, context=rc.raw_context)

        residual = fold_partial_additive_constants(ev.residual) if ev.residual is not None else None
        sym = render_expression_symbolic(residual) if residual is not None else None
        st = (
            EvaluationStatus.COMPLETE
            if ev.status is ExpressionEvaluationStatus.EVALUATED
            else (EvaluationStatus.PARTIAL if ev.status is ExpressionEvaluationStatus.PARTIAL else EvaluationStatus.UNRESOLVED)
        )
        ccy = payoff.currency if isinstance(payoff, PayoffDefinition) else None
        diags = (
            (PayoffDiagnostic(code="RESIDUAL_EXPRESSION", message=sym, severity=DiagnosticSeverity.INFO),)
            if sym is not None
            else ()
        )
        structured = expression_value_to_structured(
            payoff,
            ev.value,
            status=st,
            evaluation_mode=EvaluationMode.PARTIAL,
            unresolved=ev.unresolved_dependencies,
            currency=ccy,
            state_before=rc.state_before,
            context_fingerprint=rc.context_fingerprint,
            extra_diagnostics=diags,
        )
        return EvaluationOutcome(
            payoff_id=pid,
            backend=EvaluationBackendKind.PARTIAL,
            result=structured,
            residual_expression=residual,
            symbolic_representation=sym,
        )

    # Fallback for BasePayoff objects
    core = payoff.evaluate(rc.raw_context)
    structured = core_result_to_structured(
        payoff,
        core,
        evaluation_mode=EvaluationMode.PARTIAL,
        state_before=rc.state_before,
        context_fingerprint=rc.context_fingerprint,
        preserve_component_children=bool(core.component_results),
    )
    return EvaluationOutcome(
        payoff_id=pid,
        backend=EvaluationBackendKind.PARTIAL,
        result=structured,
        core_result=core,
    )
