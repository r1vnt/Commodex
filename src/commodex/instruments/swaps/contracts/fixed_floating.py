"""Fixed-floating swaps: a fixed price against a benchmark.

For the party receiving floating, each period settles

    C_i = Q_i x (S_i - K_i)

where S_i is the period's floating price (usually an average) and K_i the
fixed price. The two legs stay separate: the fixed payer pays Q_i x K_i and
receives Q_i x S_i, and the net is only taken afterwards, by payment date.

A negative floating price is valid. The floating leg's amount then goes the
other way, so the fixed payer pays on both legs: at a fixed price of 70 and a
floating price of -5, 10,000 barrels cost the fixed payer 750,000. No price is
floored at zero unless a contract feature says so.

The legs may have different frequencies (a monthly floating leg against a
quarterly fixed leg); each keeps its own periods and payment dates.
"""

from __future__ import annotations

from datetime import date

from ...base.parties import PartyRole
from ..base import SwapInstrument
from ..enums import QuantityKind
from ..exceptions import InvalidSwapContractError
from ..legs.fixed import FixedPriceSchedule, fixed_rule
from ..legs.floating import floating_rule
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .common import (
    PaymentDateSettlement,
    build_leg,
    build_swap,
    constant_quantity,
    settlements_by_payment_date,
)

__all__ = [
    "FIXED_LEG",
    "FLOATING_LEG",
    "check_shared_volume",
    "fixed_floating_swap",
    "floating_receiver_settlements",
]

FIXED_LEG = "FIXED"
FLOATING_LEG = "FLOATING"


def check_shared_volume(quantity_rule: LegQuantityRule, schedule: LegSchedule,
                        other: LegSchedule | None) -> None:
    """Refuse a constant per-period volume on legs with different frequencies.

    A constant quantity applies to each period, so 10,000 bbl on a quarterly
    leg against 10,000 bbl on a monthly leg would settle a third of the
    volume. Use a rate (per day) or a dated schedule instead.
    """
    if other is not None and other.frequency != schedule.frequency and quantity_rule.kind is QuantityKind.CONSTANT:
        raise InvalidSwapContractError(
            "The legs have different frequencies, so a constant per-period quantity would settle different "
            "volumes; state the volume as a rate or a dated schedule")


def fixed_floating_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                        termination_date: date, commodity, benchmark, currency: str, schedule: LegSchedule,
                        fixed_price=None, fixed_schedule: FixedPriceSchedule | None = None,
                        quantity=None, unit: str | None = None, quantity_rule: LegQuantityRule | None = None,
                        floating_schedule: LegSchedule | None = None, averaging="arithmetic_mean",
                        fixing_day: str | None = None, multiplier=1, differential=0,
                        fixed_payer=PartyRole.FIXED_PAYER, floating_payer=PartyRole.FLOATING_PAYER,
                        rounding: LegRounding | None = None, **options) -> SwapInstrument:
    """A fixed-for-floating commodity swap.

    ``schedule`` is the fixed leg's schedule and, unless ``floating_schedule``
    is given, the floating leg's too. Give ``quantity`` and ``unit`` for a
    constant volume, or a ``quantity_rule`` for a scheduled, rate-based or
    production-linked one; both legs use it. ``averaging`` None prices each
    floating period on a single fixing day (``fixing_day``, "last" by default).
    """
    quantity_rule = quantity_rule or constant_quantity(quantity, unit)
    check_shared_volume(quantity_rule, schedule, floating_schedule)
    fixed = build_leg(leg_id=FIXED_LEG, payer=fixed_payer, receiver=floating_payer,
                      rule=fixed_rule(currency=currency, price=fixed_price, schedule=fixed_schedule,
                                      unit=quantity_rule.unit),
                      quantity_rule=quantity_rule, schedule=schedule, currency=currency, commodity=commodity,
                      rounding=rounding)
    floating = build_leg(leg_id=FLOATING_LEG, payer=floating_payer, receiver=fixed_payer,
                         rule=floating_rule(currency=currency, benchmarks=[benchmark], averaging=averaging,
                                            unit=quantity_rule.unit, multiplier=multiplier,
                                            differential=differential, fixing_day=fixing_day),
                         quantity_rule=quantity_rule, schedule=floating_schedule or schedule, currency=currency,
                         commodity=commodity, rounding=rounding)
    return build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=(fixed, floating),
                      options=options)


def floating_receiver_settlements(instrument: SwapInstrument, inputs=None, *,
                                  calendar=None) -> tuple[PaymentDateSettlement, ...]:
    """Each payment date's net for the floating receiver (the fixed payer): floating less fixed."""
    receiver = instrument.leg(FLOATING_LEG).receiver
    return settlements_by_payment_date(instrument, receiver, inputs, calendar=calendar)
