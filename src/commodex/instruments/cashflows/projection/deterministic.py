"""Projections with no uncertainty in the method: known amounts and amounts evaluated from supplied inputs.

* ``DETERMINISTIC``: the contract already fixes the amount. It stays a
  determined obligation (known amount, status SCHEDULED) unless it is
  converted into another settlement currency at an *assumed* FX rate. Then
  it becomes a projection, because the rate is not contractual.
* ``INPUT_BASED`` (and ``SCENARIO_BASED``, which evaluates the same way under a
  scenario's assumptions): the spec's evaluator is applied to the forward
  prices, rates and quantities in the assumptions. The result is always a
  projection, and the sign decides who pays.

Missing inputs or FX rates go to the missing-data policy in :mod:`.unresolved`.
"""

from __future__ import annotations

from ..amounts import AnyCashFlowAmount, KnownAmount, ZeroAmount
from ..direction import resolve_signed_obligation
from ..enums import CalculationStatus, CashFlowStatus, ObligationStatus
from ..status import CashFlowState
from .models import ProjectedCashFlowItem
from .support import ZERO, SpecContext, resolve_numeric_inputs
from .unresolved import handle_missing_inputs

__all__ = ["project_deterministic", "project_from_inputs"]


def project_deterministic(ctx: SpecContext) -> ProjectedCashFlowItem | None:
    """A contractually fixed amount, determined unless converted at an assumed FX rate."""
    spec = ctx.spec
    if spec.deterministic_amount is None:
        raise ValueError(f"DETERMINISTIC spec {spec.cashflow_id} requires deterministic_amount")
    converted, currency, fx_used, fx_missing = ctx.apply_fx(spec.deterministic_amount)
    if converted is None:
        return handle_missing_inputs(ctx, fx_missing)
    obl = resolve_signed_obligation(
        converted, str(currency), nominal_payer=spec.nominal_payer, nominal_receiver=spec.nominal_receiver,
    )
    determined = not fx_used
    amount: AnyCashFlowAmount
    if determined:
        amount = (
            ZeroAmount(currency=currency, known_inputs=spec.known_terms)
            if obl.magnitude == ZERO
            else KnownAmount(value=obl.magnitude, currency=currency, known_inputs=spec.known_terms)
        )
        status, calc = CashFlowStatus.SCHEDULED, CalculationStatus.DETERMINED
    else:
        amount = ctx.projected_amount(obl.magnitude, currency, fx_used)
        status, calc = CashFlowStatus.PROJECTED, CalculationStatus.PROJECTED
    cf = ctx.cashflow(
        amount=amount,
        currency=currency,
        direction=obl.direction_for(ctx.perspective),
        payer=obl.payer,
        receiver=obl.receiver,
        status=status,
        state=CashFlowState(calculation_status=calc),
        metadata=ctx.metadata(is_determined=determined, used_keys=fx_used),
    )
    return ProjectedCashFlowItem(method=spec.method, cashflow=cf, is_determined_obligation=determined,
                                 used_assumption_keys=fx_used)


def project_from_inputs(ctx: SpecContext) -> ProjectedCashFlowItem | None:
    """Evaluate the spec from assumed inputs (INPUT_BASED and SCENARIO_BASED)."""
    spec = ctx.spec
    resolved, missing = resolve_numeric_inputs(spec, ctx.assumptions)
    if missing:
        return handle_missing_inputs(ctx, missing)
    if spec.evaluator is None:
        raise ValueError(f"{spec.method.value} spec {spec.cashflow_id} requires an evaluator callable")
    converted, currency, fx_used, fx_missing = ctx.apply_fx(spec.evaluator(resolved))
    if converted is None:
        return handle_missing_inputs(ctx, fx_missing)
    return ctx.projected_item(converted, currency, (*resolved.keys(), *fx_used), ObligationStatus.ACTIVE)
