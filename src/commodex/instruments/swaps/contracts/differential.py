"""Differential swaps: a fixed differential against a floating differential.

The floating leg pays the spread between two benchmarks, (A - B), computed per
fixing day and averaged over the period. The fixed leg pays the agreed
differential K. For the party receiving floating:

    C_i = Q_i x ((A - B)_i - K)

Both the floating spread and K may be negative; nothing is floored.
"""

from __future__ import annotations

from datetime import date

from ...base.parties import PartyRole
from ..base import SwapInstrument
from ..enums import ReferenceType
from ..exceptions import InvalidSwapContractError
from ..legs.fixed import fixed_rule
from ..legs.floating import floating_rule
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .common import build_leg, build_swap, constant_quantity

__all__ = ["FIXED_DIFFERENTIAL_LEG", "FLOATING_DIFFERENTIAL_LEG", "differential_swap"]

FIXED_DIFFERENTIAL_LEG = "FIXED_DIFFERENTIAL"
FLOATING_DIFFERENTIAL_LEG = "FLOATING_DIFFERENTIAL"


def differential_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                      termination_date: date, commodity, long_benchmark, short_benchmark, fixed_differential,
                      currency: str, schedule: LegSchedule, quantity=None, unit: str | None = None,
                      quantity_rule: LegQuantityRule | None = None, averaging="arithmetic_mean",
                      fixed_payer=PartyRole.FIXED_PAYER, floating_payer=PartyRole.FLOATING_PAYER,
                      rounding: LegRounding | None = None, common_pricing=None, **options) -> SwapInstrument:
    """``fixed_payer`` pays ``fixed_differential`` and receives ``long_benchmark - short_benchmark``."""
    if long_benchmark.benchmark_id == short_benchmark.benchmark_id:
        raise InvalidSwapContractError("A differential swap needs two different benchmarks")
    quantity_rule = quantity_rule or constant_quantity(quantity, unit)
    fixed = build_leg(leg_id=FIXED_DIFFERENTIAL_LEG, payer=fixed_payer, receiver=floating_payer,
                      rule=fixed_rule(currency=currency, price=fixed_differential, unit=quantity_rule.unit),
                      quantity_rule=quantity_rule, schedule=schedule, currency=currency, commodity=commodity,
                      rounding=rounding)
    floating = build_leg(leg_id=FLOATING_DIFFERENTIAL_LEG, payer=floating_payer, receiver=fixed_payer,
                         rule=floating_rule(currency=currency, benchmarks=[long_benchmark, short_benchmark],
                                            weights=["1", "-1"], averaging=averaging, unit=quantity_rule.unit,
                                            reference_type=ReferenceType.SPREAD),
                         quantity_rule=quantity_rule, schedule=schedule, currency=currency, commodity=commodity,
                         rounding=rounding)
    return build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=(fixed, floating),
                      options=options,
                      common_pricing=common_pricing)
