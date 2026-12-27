"""Production-linked swaps: the quantity comes from metered or reported output.

Both legs use one production rule, so they always settle the same volume. A
period's volume is unknown until its report arrives, and the period stays
unresolved until then: no forecast or nominal volume is substituted.
``share`` scales the reported output (e.g. 0.6 for a 60% hedge).
"""

from __future__ import annotations

from datetime import date

from ...base.parties import PartyRole
from ..base import SwapInstrument
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .fixed_floating import fixed_floating_swap

__all__ = ["production_linked_swap", "production_quantity"]


def production_quantity(*, production_key: str, unit: str, share=1) -> LegQuantityRule:
    """A quantity taken from the volume reported under ``production_key``, times ``share``."""
    return LegQuantityRule(kind="production_linked", unit=unit, production_key=production_key, share=share)


def production_linked_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                           termination_date: date, commodity, benchmark, fixed_price, currency: str,
                           schedule: LegSchedule, production_key: str, unit: str, share=1,
                           averaging="arithmetic_mean", fixed_payer=PartyRole.FIXED_PAYER,
                           floating_payer=PartyRole.FLOATING_PAYER, rounding: LegRounding | None = None,
                           **options) -> SwapInstrument:
    """A fixed-floating swap on reported output: volumes arrive in ``LegInputs.volumes``."""
    return fixed_floating_swap(
        instrument_id=instrument_id, specification=specification, trade_date=trade_date,
        effective_date=effective_date, termination_date=termination_date, commodity=commodity, benchmark=benchmark,
        currency=currency, schedule=schedule, fixed_price=fixed_price,
        quantity_rule=production_quantity(production_key=production_key, unit=unit, share=share),
        averaging=averaging, fixed_payer=fixed_payer, floating_payer=floating_payer, rounding=rounding, **options)
