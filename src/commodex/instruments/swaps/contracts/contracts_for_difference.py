"""Contracts for difference: short-dated differential swaps and strike-price contracts.

Two different contracts share the name:

* **Short-dated differential swaps** (oil-market CFDs): one or a few weekly
  periods, each settling the spread between two floating references, such as
  a physical benchmark against the forward market, plus an agreed fixed
  differential. Both legs float.
* **Strike-price contracts** (power-market CfDs): a generator receives the
  strike price and pays the market reference on its metered output, so it
  earns the strike whatever the market does. When the reference is above the
  strike the generator pays the difference back.

A negative reference price is paid through as it is. Many strike-price
contracts suspend payment in negative-price hours; that is a contract feature
(``features/``), never a silent floor.
"""

from __future__ import annotations

from datetime import date

from ...base.parties import PartyRole
from ..base import SwapInstrument
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .basis import basis_swap
from .common import constant_quantity
from .fixed_floating import fixed_floating_swap
from .production_linked import production_quantity

__all__ = ["short_dated_differential", "strike_price_contract"]


def short_dated_differential(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                             termination_date: date, commodity, reference, forward_reference, differential,
                             currency: str, schedule: LegSchedule, quantity, unit: str,
                             averaging="arithmetic_mean", reference_payer=PartyRole.PAYER,
                             forward_payer=PartyRole.RECEIVER, rounding: LegRounding | None = None, common_pricing=None,
                             **options) -> SwapInstrument:
    """``reference_payer`` pays ``reference`` and receives ``forward_reference + differential`` each period.

    Pass a weekly ``schedule`` for the usual one-week periods.
    """
    return basis_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, commodity=commodity,
                      first_benchmark=reference, second_benchmark=forward_reference, currency=currency,
                      schedule=schedule, quantity=quantity, unit=unit, spread=differential, spread_on="SECOND",
                      averaging=averaging, first_payer=reference_payer, second_payer=forward_payer,
                      rounding=rounding, common_pricing=common_pricing, **options)


def strike_price_contract(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                          termination_date: date, commodity, reference, strike_price, currency: str,
                          schedule: LegSchedule, unit: str, production_key: str | None = None, share=1,
                          quantity=None, quantity_rule: LegQuantityRule | None = None, averaging=None,
                          generator=PartyRole.SUPPLIER, counterparty=PartyRole.OFFTAKER,
                          rounding: LegRounding | None = None, **options) -> SwapInstrument:
    """``generator`` receives ``strike_price`` and pays ``reference`` on its metered output.

    The volume is the output reported under ``production_key`` (times
    ``share``), or a fixed ``quantity`` / ``quantity_rule`` for a baseload
    contract. ``averaging`` None settles on a single reference price per
    period; pass a method for a period-average reference.
    """
    if quantity_rule is None:
        quantity_rule = (production_quantity(production_key=production_key, unit=unit, share=share)
                         if production_key is not None else constant_quantity(quantity, unit))
    return fixed_floating_swap(
        instrument_id=instrument_id, specification=specification, trade_date=trade_date,
        effective_date=effective_date, termination_date=termination_date, commodity=commodity, benchmark=reference,
        currency=currency, schedule=schedule, fixed_price=strike_price, quantity_rule=quantity_rule,
        averaging=averaging, fixed_payer=counterparty, floating_payer=generator, rounding=rounding, **options)
