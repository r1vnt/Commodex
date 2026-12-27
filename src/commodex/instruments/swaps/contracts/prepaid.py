"""Prepaid swaps: one side pays early in exchange for later payments.

The buyer pays the whole fixed consideration once, at the start, and then
receives the floating value of each period's volume as it settles. The
prepaid leg is a single period covering the swap's life, paid in advance; its
quantity is the sum of the floating leg's volumes, so both legs cover exactly
the same barrels.

The volumes must be known when the swap is agreed. A production-linked prepay
has no fixed consideration to pay up front and is refused. The discounting
that sets the prepaid price is the parties' business: the price is an input.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ...base.parties import PartyRole
from ...cashflows.schedules.payment_lags import PaymentLag
from ..base import SwapInstrument
from ..enums import PaymentTiming
from ..exceptions import InvalidSwapContractError
from ..legs.fixed import fixed_rule
from ..legs.floating import floating_rule
from ..terms import SwapSettlementTerms
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .common import build_leg, build_swap, constant_quantity

__all__ = ["PREPAID_LEG", "REPAYMENT_LEG", "prepaid_swap"]

PREPAID_LEG = "PREPAID"
REPAYMENT_LEG = "REPAYMENT"


def prepaid_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                 termination_date: date, commodity, benchmark, prepaid_price, currency: str, schedule: LegSchedule,
                 quantity=None, unit: str | None = None, quantity_rule: LegQuantityRule | None = None,
                 averaging="arithmetic_mean", prepayment_lag: PaymentLag | None = None,
                 buyer=PartyRole.BUYER, seller=PartyRole.SELLER, rounding: LegRounding | None = None,
                 **options) -> SwapInstrument:
    """``buyer`` pays ``prepaid_price`` x total volume up front; ``seller`` pays the floating value per period.

    ``prepayment_lag`` counts from the effective date (default: same day).
    """
    quantity_rule = quantity_rule or constant_quantity(quantity, unit)
    settlement = options.pop("settlement_terms", None) or SwapSettlementTerms(payment_timing=PaymentTiming.UPFRONT)
    if settlement.payment_timing is not PaymentTiming.UPFRONT:
        raise InvalidSwapContractError("A prepaid swap's settlement terms say payment is up front")
    repayment = build_leg(leg_id=REPAYMENT_LEG, payer=seller, receiver=buyer,
                          rule=floating_rule(currency=currency, benchmarks=[benchmark], averaging=averaging,
                                             unit=quantity_rule.unit),
                          quantity_rule=quantity_rule, schedule=schedule, currency=currency, commodity=commodity,
                          rounding=rounding)
    volumes = [p.quantity for p in repayment.periods(effective_date, termination_date)]
    if not volumes or any(v is None for v in volumes):
        raise InvalidSwapContractError(
            "A prepaid swap needs every period's volume when it is agreed; this one depends on later reports")
    total = sum(volumes, Decimal(0))
    prepaid_schedule = LegSchedule(frequency="once", payment_lag=prepayment_lag or PaymentLag(offset=0),
                                   in_advance=True, calendar_reference=schedule.calendar_reference)
    prepaid = build_leg(leg_id=PREPAID_LEG, payer=buyer, receiver=seller,
                        rule=fixed_rule(currency=currency, price=prepaid_price, unit=quantity_rule.unit),
                        quantity_rule=constant_quantity(total, quantity_rule.unit), schedule=prepaid_schedule,
                        currency=currency, commodity=commodity, rounding=rounding,
                        description=f"prepayment for {total} {quantity_rule.unit}")
    return build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=(prepaid, repayment),
                      options={**options, "settlement_terms": settlement})
