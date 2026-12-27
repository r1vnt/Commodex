"""Basis swaps: two floating references, with an optional fixed spread.

One party pays the first benchmark (plus the spread, if any) and receives the
second. Each leg prices its own benchmark over its own window, so the legs can
average differently or use different lags. The spread is the agreed fixed
amount per unit added to one leg; it may be negative.
"""

from __future__ import annotations

from datetime import date

from ...base.parties import PartyRole
from ..base import SwapInstrument
from ..exceptions import InvalidSwapContractError
from ..legs.floating import floating_rule
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .common import build_leg, build_swap, constant_quantity
from .fixed_floating import check_shared_volume

__all__ = ["FIRST_LEG", "SECOND_LEG", "basis_swap"]

FIRST_LEG = "FIRST"
SECOND_LEG = "SECOND"


def basis_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date, termination_date: date,
               commodity, first_benchmark, second_benchmark, currency: str, schedule: LegSchedule,
               quantity=None, unit: str | None = None, quantity_rule: LegQuantityRule | None = None,
               spread=0, spread_on: str = FIRST_LEG, averaging="arithmetic_mean",
               second_averaging="same", second_schedule: LegSchedule | None = None,
               first_payer=PartyRole.PAYER, second_payer=PartyRole.RECEIVER,
               rounding: LegRounding | None = None, common_pricing=None, **options) -> SwapInstrument:
    """A floating-for-floating swap: ``first_payer`` pays ``first_benchmark`` and receives ``second_benchmark``.

    ``spread`` is added to the leg named by ``spread_on`` (``"FIRST"`` or
    ``"SECOND"``). ``second_averaging`` defaults to the first leg's method.
    """
    if first_benchmark.benchmark_id == second_benchmark.benchmark_id:
        raise InvalidSwapContractError("A basis swap needs two different benchmarks")
    if spread_on not in (FIRST_LEG, SECOND_LEG):
        raise InvalidSwapContractError(f"spread_on is {FIRST_LEG!r} or {SECOND_LEG!r}")
    quantity_rule = quantity_rule or constant_quantity(quantity, unit)
    check_shared_volume(quantity_rule, schedule, second_schedule)
    second_averaging = averaging if second_averaging == "same" else second_averaging
    legs = []
    for leg_id, benchmark, method, payer, receiver, leg_schedule in (
            (FIRST_LEG, first_benchmark, averaging, first_payer, second_payer, schedule),
            (SECOND_LEG, second_benchmark, second_averaging, second_payer, first_payer, second_schedule or schedule)):
        rule = floating_rule(currency=currency, benchmarks=[benchmark], averaging=method, unit=quantity_rule.unit,
                             differential=spread if leg_id == spread_on else 0)
        legs.append(build_leg(leg_id=leg_id, payer=payer, receiver=receiver, rule=rule, quantity_rule=quantity_rule,
                              schedule=leg_schedule, currency=currency, commodity=commodity, rounding=rounding))
    return build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=legs, options=options,
                      common_pricing=common_pricing)
