"""Calendar spread swaps: one benchmark, two pricing periods.

Both legs average the same benchmark. The later leg prices over each
calculation period; the earlier leg prices over the same span shifted back
by ``offset_months``. Each period therefore settles the change in the
benchmark's average between the two windows, e.g. March against December
for an offset of three months.

Spreads between two listed futures months over the same days are a
contract-selection question, not a dating one: price each leg from its own
pinned nearby contract (see :mod:`..pricing.futures_based`).
"""

from __future__ import annotations

from datetime import date

from ...base.parties import PartyRole
from ...base.references import BenchmarkReference
from ..base import SwapInstrument
from ..contracts.common import build_leg, build_swap, constant_quantity
from ..exceptions import InvalidSwapContractError
from ..legs.floating import floating_rule
from ..types import LegQuantityRule, LegRounding, LegSchedule

__all__ = ["EARLIER_LEG", "LATER_LEG", "calendar_spread_swap"]

EARLIER_LEG = "EARLIER"
LATER_LEG = "LATER"


def calendar_spread_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                         termination_date: date, commodity, benchmark: BenchmarkReference, currency: str,
                         schedule: LegSchedule, offset_months: int, quantity=None, unit: str | None = None,
                         quantity_rule: LegQuantityRule | None = None, spread=0, averaging="arithmetic_mean",
                         later_receiver=PartyRole.RECEIVER, later_payer=PartyRole.PAYER,
                         rounding: LegRounding | None = None, **options) -> SwapInstrument:
    """``later_receiver`` receives the later window's average and pays the earlier window's plus ``spread``.

    Both windows use the one benchmark's publication days, so no common
    pricing term is needed.
    """
    if isinstance(offset_months, bool) or not isinstance(offset_months, int) or offset_months < 1:
        raise InvalidSwapContractError("offset_months is a positive whole number of months")
    quantity_rule = quantity_rule or constant_quantity(quantity, unit)
    legs = []
    for leg_id, lag, payer, receiver, differential in (
            (LATER_LEG, 0, later_payer, later_receiver, 0),
            (EARLIER_LEG, offset_months, later_receiver, later_payer, spread)):
        rule = floating_rule(currency=currency, benchmarks=[benchmark], averaging=averaging, unit=quantity_rule.unit,
                             lag_months=lag, differential=differential)
        legs.append(build_leg(leg_id=leg_id, payer=PartyRole(payer), receiver=PartyRole(receiver), rule=rule,
                              quantity_rule=quantity_rule, schedule=schedule, currency=currency,
                              commodity=commodity, rounding=rounding,
                              description=f"{benchmark.benchmark_id} priced {lag} months before the period"
                              if lag else f"{benchmark.benchmark_id} priced over the period"))
    return build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=legs, options=options,
                      common_pricing=None)
