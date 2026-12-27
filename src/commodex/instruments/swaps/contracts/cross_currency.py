"""Cross-currency swaps: legs paid in different currencies.

Each leg prices and pays in its own currency, so the two payment streams never
net against each other: on a shared date they are two gross payments. When a
leg prices in one currency but pays in another (a quanto, or a floating
conversion), the settlement terms must state the conversion; the swap refuses
to build otherwise.

The common commodity case is a fixed price in one currency against a
benchmark in another, e.g. a EUR fixed price per barrel against Brent in USD.
"""

from __future__ import annotations

from datetime import date

from ...base.parties import PartyRole
from ..base import SwapInstrument
from ..exceptions import InvalidSwapContractError
from ..legs.fixed import fixed_rule
from ..legs.floating import floating_rule
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .common import build_leg, build_swap, constant_quantity
from .fixed_floating import check_shared_volume

__all__ = ["cross_currency_swap"]


def cross_currency_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                        termination_date: date, commodity, benchmark, fixed_price, fixed_currency: str,
                        floating_currency: str | None = None, schedule: LegSchedule, quantity=None,
                        unit: str | None = None, quantity_rule: LegQuantityRule | None = None,
                        averaging="arithmetic_mean", floating_schedule: LegSchedule | None = None,
                        fixed_payer=PartyRole.FIXED_PAYER, floating_payer=PartyRole.FLOATING_PAYER,
                        rounding: LegRounding | None = None, **options) -> SwapInstrument:
    """A fixed price paid in ``fixed_currency`` against ``benchmark`` paid in ``floating_currency``.

    ``floating_currency`` defaults to the benchmark's own currency. Pass
    ``settlement_terms`` with the FX terms if the floating leg converts.
    """
    floating_currency = floating_currency or benchmark.currency
    if floating_currency is None:
        raise InvalidSwapContractError("State floating_currency: the benchmark names no currency")
    if str(fixed_currency) == str(floating_currency):
        raise InvalidSwapContractError(
            "Both legs pay in one currency: that is a fixed-floating swap, not a cross-currency one")
    quantity_rule = quantity_rule or constant_quantity(quantity, unit)
    check_shared_volume(quantity_rule, schedule, floating_schedule)
    fixed = build_leg(leg_id="FIXED", payer=fixed_payer, receiver=floating_payer,
                      rule=fixed_rule(currency=fixed_currency, price=fixed_price, unit=quantity_rule.unit),
                      quantity_rule=quantity_rule, schedule=schedule, currency=fixed_currency, commodity=commodity,
                      rounding=rounding)
    floating = build_leg(leg_id="FLOATING", payer=floating_payer, receiver=fixed_payer,
                         rule=floating_rule(currency=benchmark.currency or floating_currency, benchmarks=[benchmark],
                                            averaging=averaging, unit=quantity_rule.unit),
                         quantity_rule=quantity_rule, schedule=floating_schedule or schedule,
                         currency=floating_currency, commodity=commodity, rounding=rounding)
    return build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=(fixed, floating),
                      options=options)
