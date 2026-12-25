"""Fixed and unfixed quantity.

A contract's quantity is unfixed until its final price is determined. An
average-price contract fixes gradually: during its averaging period the
fixed part grows by one share per published fixing and the unfixed part
falls. The two parts are reported separately and always add up to the
whole quantity. A partial average is never treated as a final price.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, localcontext
from enum import StrEnum
from fractions import Fraction

from ..base import FuturesInstrument
from ..enums import ContractVariant
from ..exceptions import FuturesValidationError
from ..settlement.final import FinalPrice, FinalPriceStatus
from .contracts import FuturesExposure

__all__ = ["FixingSplit", "FixingStage", "fixing_split"]


class FixingStage(StrEnum):
    BEFORE_AVERAGING = "before_averaging"  # average-price contract, no fixing day reached yet
    AVERAGING = "averaging"  # some fixings published, some outstanding
    AWAITING_FINAL = "awaiting_final"  # every fixing published (or none applies), final price not yet final
    FINAL = "final"  # the final price is determined


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingSplit:
    exposure_id: str
    instrument_id: str
    stage: FixingStage
    quantity: Decimal  # signed
    fixed_quantity: Decimal
    unfixed_quantity: Decimal
    observed: int = 0  # fixings published by the cutoff
    expected: int = 0
    outstanding_days: tuple[date, ...] = ()
    exact: bool = True  # False when the fixed share had no finite decimal form

    @property
    def fixed_fraction(self) -> Decimal:
        return Decimal(self.observed) / Decimal(self.expected) if self.expected else (
            Decimal(1) if self.stage is FixingStage.FINAL else Decimal(0))


def fixing_split(exposure: FuturesExposure, instrument: FuturesInstrument, *, as_of: datetime,
                 fixings: Mapping[date, object] | None = None, final: FinalPrice | None = None,
                 calendar=None, precision: int = 34) -> FixingSplit:
    """Split ``exposure`` into fixed and unfixed quantity at ``as_of``.

    ``fixings`` are the published averaging fixings (only days up to
    ``as_of`` count). ``final`` is the final price record if one exists; an
    estimate does not fix anything beyond the observed fixings.
    """
    if exposure.instrument_id != str(instrument.instrument_id):
        raise FuturesValidationError("The exposure is in another contract")
    quantity = exposure.quantity
    final_known = final is not None and final.status is FinalPriceStatus.FINAL \
        and final.instrument_id == exposure.instrument_id and final.received_at <= as_of
    if final_known:
        return FixingSplit(exposure_id=exposure.exposure_id, instrument_id=exposure.instrument_id,
                           stage=FixingStage.FINAL, quantity=quantity, fixed_quantity=quantity,
                           unfixed_quantity=Decimal(0))
    rules = instrument.variant(ContractVariant.AVERAGE_PRICE)
    if rules is None:
        return FixingSplit(exposure_id=exposure.exposure_id, instrument_id=exposure.instrument_id,
                           stage=FixingStage.AWAITING_FINAL, quantity=quantity, fixed_quantity=Decimal(0),
                           unfixed_quantity=quantity)
    days = rules.fixing_days(instrument, calendar)
    cutoff = as_of.date()
    published = {d for d in (fixings or {}) if d <= cutoff}
    observed = sum(1 for d in days if d in published)
    outstanding = tuple(d for d in days if d not in published)
    with localcontext() as ctx:
        ctx.prec = precision
        fixed = quantity * observed / len(days) if days else Decimal(0)
    exact = Fraction(quantity) * observed / len(days) == Fraction(fixed) if days else True
    if observed == 0:
        stage = FixingStage.BEFORE_AVERAGING
    elif outstanding:
        stage = FixingStage.AVERAGING
    else:
        stage = FixingStage.AWAITING_FINAL
    return FixingSplit(exposure_id=exposure.exposure_id, instrument_id=exposure.instrument_id, stage=stage,
                       quantity=quantity, fixed_quantity=fixed, unfixed_quantity=quantity - fixed,
                       observed=observed, expected=len(days), outstanding_days=outstanding, exact=exact)
