"""Resolve the contractual dates of a forward: delivery, pricing, payment and maturity."""

from __future__ import annotations

from ..results.diagnostics import ComponentStatus, Requirement, RequirementKind
from ..results.quantity_result import ForwardPeriodResult
from .dates import fixing_date


def resolve_periods(state) -> ForwardPeriodResult:
    contract, inputs = state.contract, state.inputs
    instrument = contract.instrument
    periods, delivery = instrument.periods, instrument.delivery_terms
    fixing_dates = tuple(sorted({d for f in state.fixings if (d := fixing_date(f)) is not None}
                                | set(periods.fixing_dates)))
    payment_dates = tuple(periods.payment_dates)
    if not payment_dates and inputs.payment_date is not None:
        payment_dates = (inputs.payment_date,)
    requirements = []
    if not payment_dates:
        requirements.append(Requirement(requirement_id="payment_date", component="periods",
                                        kind=RequirementKind.INPUT, leg_id=state.leg_id,
                                        description="No contractual payment date and none supplied"))
    if not contract.financial and (delivery.delivery_start is None or delivery.delivery_end is None):
        requirements.append(Requirement(requirement_id="delivery_period", component="periods",
                                        kind=RequirementKind.INPUT, leg_id=state.leg_id,
                                        description="The delivery period is not defined"))
    status = ComponentStatus.PARTIAL if requirements else ComponentStatus.RESOLVED
    return ForwardPeriodResult(
        status=status, trade_date=instrument.trade_date, delivery_start=delivery.delivery_start,
        delivery_end=delivery.delivery_end, pricing_start=fixing_dates[0] if fixing_dates else None,
        pricing_end=fixing_dates[-1] if fixing_dates else None, fixing_dates=fixing_dates,
        final_price_determination=contract.price_setting_date or periods.final_price_determination,
        payment_dates=payment_dates, maturity_date=instrument.maturity_date, requirements=tuple(requirements),
    )


__all__ = ["resolve_periods"]
