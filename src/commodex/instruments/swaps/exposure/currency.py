"""Currency exposure of unpaid leg periods (section 16).

Every unpaid leg period is a commitment in its payment currency. Once the
amount is determined the record carries it (less anything already paid);
before then the currency is known but the amount is not, and it stays None.
A leg priced in one currency and paid in another also has an FX exposure
between the two until the conversion rate is fixed.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...base.parties import PartyRole
from ..base import SwapInstrument
from ..enums import PeriodDeterminationState, PeriodPaymentState
from ..settlement.determination import PeriodStatus
from .volume import leg_sign

__all__ = ["CurrencyExposure", "FxExposure", "currency_exposures", "currency_totals", "fx_exposures"]

_DETERMINED = (PeriodDeterminationState.DETERMINED, PeriodDeterminationState.REVISED)
_CLOSED = (PeriodPaymentState.PAID, PeriodPaymentState.CANCELLED)


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencyExposure:
    """One unpaid leg period in its payment currency, signed: positive received, negative paid."""

    instrument_id: str
    leg_id: str
    period_id: str
    perspective: str
    currency: str
    amount: Decimal | None  # outstanding amount once determined; None before
    determined: bool
    payment_date: date

    @property
    def exposure_id(self) -> str:
        return f"{self.instrument_id}:{self.leg_id}:{self.period_id}:currency"


@dataclass(frozen=True, slots=True, kw_only=True)
class FxExposure:
    """A leg priced in one currency and paid in another, whose conversion rate is not yet fixed."""

    instrument_id: str
    leg_id: str
    period_id: str
    price_currency: str
    payment_currency: str
    payment_date: date


def currency_exposures(instrument: SwapInstrument, statuses: Iterable[PeriodStatus], *,
                       perspective: PartyRole | str) -> tuple[CurrencyExposure, ...]:
    """A record for each leg period not yet fully paid or cancelled, from :func:`determine_periods` statuses."""
    found = []
    for status in statuses:
        if status.payment_state in _CLOSED:
            continue
        leg = instrument.leg(status.leg_id)
        determined = status.determination_state in _DETERMINED and status.amount.amount is not None
        amount = None
        if determined:
            amount = leg_sign(leg, perspective) * (status.amount.amount - status.paid)
        found.append(CurrencyExposure(
            instrument_id=str(instrument.instrument_id), leg_id=str(status.leg_id), period_id=str(status.period_id),
            perspective=PartyRole(perspective).value, currency=str(leg.payment_currency), amount=amount,
            determined=determined, payment_date=status.payment_date))
    return tuple(found)


def fx_exposures(instrument: SwapInstrument, statuses: Iterable[PeriodStatus]) -> tuple[FxExposure, ...]:
    """Converted legs whose period amount has no FX rate fixed yet."""
    found = []
    for status in statuses:
        leg = instrument.leg(status.leg_id)
        if not leg.converted or status.payment_state in _CLOSED or status.amount.fx_rate is not None:
            continue
        found.append(FxExposure(instrument_id=str(instrument.instrument_id), leg_id=str(status.leg_id),
                                period_id=str(status.period_id), price_currency=str(leg.price_rule.price_currency),
                                payment_currency=str(leg.payment_currency), payment_date=status.payment_date))
    return tuple(found)


def currency_totals(exposures: Iterable[CurrencyExposure]) -> dict[str, Decimal | None]:
    """Known outstanding amounts per currency; a currency with any undetermined amount totals None."""
    totals: dict[str, Decimal | None] = {}
    for e in exposures:
        if e.currency in totals and totals[e.currency] is None:
            continue
        totals[e.currency] = None if e.amount is None else totals.get(e.currency, Decimal(0)) + e.amount
    return totals
