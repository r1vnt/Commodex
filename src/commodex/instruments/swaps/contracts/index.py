"""Index swaps: an index return against a fee or financing leg.

The return leg pays notional x (L_end / L_start - 1) each period, and the
other party pays for it:

* **Total return** on a total-return index: the return leg against a
  financing leg at a rate benchmark plus a spread, because the index already
  includes collateral interest.
* **Excess return** on an excess-return index: the return leg against a fixed
  fee rate, because the index carries no collateral interest to finance.

Index construction (weights, rolls, the index level itself) belongs to
``indices/``; this package takes the published level as a fixing.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from ...base.parties import PartyRole
from ..base import SwapInstrument
from ..exceptions import InvalidSwapContractError
from ..legs.financing import financing_rule
from ..legs.total_return import total_return_rule
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .common import build_leg, build_swap

__all__ = ["FINANCING_LEG", "RETURN_LEG", "ReturnType", "index_swap"]

RETURN_LEG = "RETURN"
FINANCING_LEG = "FINANCING"


class ReturnType(StrEnum):
    TOTAL = "total"
    EXCESS = "excess"


def index_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date, termination_date: date,
               commodity, index, initial_level, notional, currency: str, schedule: LegSchedule, return_type="excess",
               day_count_convention: str = "ACT/360", fee_rate=None, financing_benchmark=None, spread=0,
               compounding: bool = False, financing_schedule: LegSchedule | None = None,
               return_receiver=PartyRole.RECEIVER, return_payer=PartyRole.PAYER,
               rounding: LegRounding | None = None, **options) -> SwapInstrument:
    """``return_receiver`` receives the index return on ``notional`` and pays the fee or financing.

    ``commodity`` names what the index tracks (a single commodity or a
    sector reference), so exposure reports can place the return leg.

    ``return_type="excess"`` needs ``fee_rate``; ``"total"`` needs
    ``financing_benchmark`` (plus ``spread``; ``compounding`` for an overnight
    rate compounded in arrears).
    """
    return_type = ReturnType(return_type)
    if return_type is ReturnType.EXCESS and (fee_rate is None or financing_benchmark is not None):
        raise InvalidSwapContractError("An excess-return swap pays a fixed fee_rate, not a financing benchmark")
    if return_type is ReturnType.TOTAL and (financing_benchmark is None or fee_rate is not None):
        raise InvalidSwapContractError("A total-return swap pays a financing_benchmark plus spread, not a fee rate")
    notional_rule = LegQuantityRule(kind="notional", unit=currency, quantity=notional)
    returns = build_leg(leg_id=RETURN_LEG, payer=return_payer, receiver=return_receiver,
                        rule=total_return_rule(currency=currency, index=index, initial_level=initial_level),
                        quantity_rule=notional_rule, schedule=schedule, currency=currency, commodity=commodity,
                        rounding=rounding, description=f"{return_type.value} return on {index.benchmark_id}")
    if return_type is ReturnType.EXCESS:
        rule = financing_rule(currency=currency, rate=fee_rate, day_count_convention=day_count_convention)
    else:
        rule = financing_rule(currency=currency, benchmark=financing_benchmark, spread=spread,
                              day_count_convention=day_count_convention, compounding=compounding)
    funding = build_leg(leg_id=FINANCING_LEG, payer=return_receiver, receiver=return_payer, rule=rule,
                        quantity_rule=notional_rule, schedule=financing_schedule or schedule, currency=currency,
                        rounding=rounding)
    return build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=(returns, funding),
                      options=options)
