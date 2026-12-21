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


def _asian_residual(payoff, context):
    """Build the outstanding arithmetic payoff only where the AST captures all terms."""
    from decimal import Decimal
    from ..averaging.average_price import AveragePricePayoff
    from ..averaging.base import FixingSeries, resolve_averaging_source
    from ..expressions.arithmetic import PositivePart
    from ..expressions.variables import ObservableValue
    from ..primitives.types import _exact_decimal

    if not isinstance(payoff, AveragePricePayoff) or payoff.averaging_method != "arithmetic":
        return None, ()
    src = resolve_averaging_source(context, payoff.series_key)
    if isinstance(src, FixingSeries):
        pending = [entry.requirement.requirement_id for entry in src.entries
                   if not entry.is_accepted or (payoff.require_all_final and not entry.is_final)]
        values = [entry.accepted_record.value for entry in src.entries
                  if entry.requirement.requirement_id not in pending]
        total = len(src.entries)
    elif isinstance(src, (tuple, list)) and payoff.expected_fixing_count:
        total = payoff.expected_fixing_count
        values = list(src)
        pending = [f"{payoff.series_key}[{i}]" for i in range(len(values), total)]
    else:
        return None, ()
    if not pending or not total:
        return None, ()
    if (payoff.strike_price is None or payoff.quantity is None or payoff.rounding or payoff.quotation_scale
            or payoff.exercise_treatment != "automatic" or payoff.settlement_method != "cash"
            or not all(isinstance(v, (Decimal, str, int)) for v in values)):
        return None, tuple(pending)
    known = sum((_exact_decimal(v) for v in values), Decimal(0))
    average = Sum(Constant(known), *(ObservableValue(k) for k in pending)) / Decimal(total)
    diff = average - payoff.strike_price if payoff.right == "call" else payoff.strike_price - average
    return PositivePart(diff) * (payoff.quantity * payoff.contract_multiplier * payoff.position_side.sign), tuple(pending)


def partially_evaluate(
    payoff: Any,
    context: Any = None,
    *,
    options: EvaluationOptions | None = None,
    function_registry=None,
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
    residual = None
    if core.status != EvaluationStatus.COMPLETE:
        from dataclasses import replace
        residual, pending = _asian_residual(payoff, rc.raw_context)
        if pending:
            core = replace(core, unresolved_requirements=pending)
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
        residual_expression=residual,
    )
