"""Projections that depend on a future exercise, delivery or contractual event.

The condition is looked up in the assumptions (:func:`resolve_condition`):
an exercise assumption (a boolean, or a number that counts as true when
positive) or a delivery assumption (a boolean, or a mapping with
``"confirmed"``). Then:

* **condition unknown:** a :class:`~..amounts.ConditionalAmount`. Its true
  branch is the projected amount if the inputs are available, and its false
  branch is zero;
* **condition assumed false:** a projected zero;
* **condition assumed true:** the amount is projected as for an input-based
  spec, still marked as a conditional obligation.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from ..amounts import AnyCashFlowAmount, ConditionalAmount, ProjectedAmount, ZeroAmount
from ..enums import CalculationStatus, CashFlowStatus, ObligationStatus
from ..status import CashFlowState
from .assumptions import ProjectionAssumptions
from .models import ProjectedCashFlowItem
from .support import ZERO, SpecContext, resolve_numeric_inputs
from .unresolved import handle_missing_inputs

__all__ = ["condition_key_for", "project_conditional", "resolve_condition"]


def condition_key_for(ctx: SpecContext) -> str:
    return ctx.spec.condition_key or f"condition:{ctx.spec.cashflow_id}"


def resolve_condition(key: str, assumptions: ProjectionAssumptions) -> bool | None:
    """The assumed truth of ``key``, or None when the assumptions don't say."""
    if key in assumptions.exercise_assumptions:
        raw = assumptions.exercise_assumptions[key]
        return bool(raw) if isinstance(raw, bool) else raw > ZERO
    if key in assumptions.delivery_assumptions:
        raw = assumptions.delivery_assumptions[key]
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, Mapping) and "confirmed" in raw:
            return bool(raw["confirmed"])
    return None


def project_conditional(ctx: SpecContext) -> ProjectedCashFlowItem | None:
    """Project a conditional spec according to the assumed state of its condition."""
    spec = ctx.spec
    key = condition_key_for(ctx)
    state = resolve_condition(key, ctx.assumptions)
    resolved, missing = resolve_numeric_inputs(spec, ctx.assumptions)

    if state is None:
        if_true: AnyCashFlowAmount | None = None
        if not missing and spec.evaluator is not None:
            converted, currency, fx_used, fx_missing = ctx.apply_fx(spec.evaluator(resolved))
            if converted is not None and not fx_missing:
                if_true = ctx.projected_amount(abs(converted), currency, (*resolved.keys(), *fx_used))
        elif spec.deterministic_amount is not None:
            if_true = ProjectedAmount(
                value=abs(spec.deterministic_amount), currency=ctx.target_currency, known_inputs=spec.known_terms,
            )
        cf = ctx.cashflow(
            amount=ConditionalAmount(
                currency=ctx.target_currency,
                condition_expression=spec.condition_expression or key,
                formula=spec.formula_expression,
                if_true_amount=if_true,
                if_false_amount=ZeroAmount(currency=ctx.target_currency),
                known_inputs=spec.known_terms,
                outstanding_inputs=(key, *missing),
            ),
            status=CashFlowStatus.UNRESOLVED,
            state=CashFlowState(
                calculation_status=CalculationStatus.UNRESOLVED, obligation_status=ObligationStatus.CONDITIONAL,
            ),
            metadata=ctx.metadata(is_determined=False, used_keys=()),
        )
        return ProjectedCashFlowItem(method=spec.method, cashflow=cf, is_determined_obligation=False,
                                     missing_input_keys=(key, *missing))

    if state is False:
        cf = ctx.cashflow(
            amount=ctx.projected_amount(ZERO, ctx.target_currency, (key,)),
            status=CashFlowStatus.PROJECTED,
            state=CashFlowState(
                calculation_status=CalculationStatus.PROJECTED, obligation_status=ObligationStatus.CONDITIONAL,
            ),
            metadata=ctx.metadata(is_determined=False, used_keys=(key,)),
        )
        return ProjectedCashFlowItem(method=spec.method, cashflow=cf, is_determined_obligation=False,
                                     used_assumption_keys=(key,))

    if missing:
        return handle_missing_inputs(ctx, missing)
    raw: Decimal
    if spec.evaluator is not None:
        raw = spec.evaluator(resolved)
    elif spec.deterministic_amount is not None:
        raw = spec.deterministic_amount
    else:
        raise ValueError(f"CONDITIONAL spec {spec.cashflow_id} requires evaluator or deterministic_amount")
    converted, currency, fx_used, fx_missing = ctx.apply_fx(raw)
    if converted is None:
        return handle_missing_inputs(ctx, fx_missing)
    return ctx.projected_item(converted, currency, (key, *resolved.keys(), *fx_used), ObligationStatus.CONDITIONAL)
