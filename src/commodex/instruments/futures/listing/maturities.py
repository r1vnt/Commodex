"""Listed maturities: tenors as futures maturities, and delivery month versus expiry month.

A contract's maturity is its delivery (or settlement) period. Its expiry is a
lifecycle date and can fall in an earlier month: crude oil stops trading in the
month before delivery. :func:`maturity_timing` keeps the two apart, so code
never treats a ``Z`` contract as expiring in December just because it delivers
then.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from ....core.calendar.lifecycle.enums import ContractEventType
from ....core.calendar.tenors import tenor_to_date_range
from ....core.calendar.types import YearMonth
from ..enums import MaturityType
from ..exceptions import InvalidFuturesMaturityError
from ..types import FuturesMaturity

__all__ = ["MaturityTiming", "in_delivery_risk", "maturity_for_tenor", "maturity_timing"]


def maturity_for_tenor(tenor, maturity_type: MaturityType | str | None = None) -> FuturesMaturity:
    """The futures maturity of a core calendar tenor.

    A ``YearMonth`` is a monthly maturity and a ``date`` a daily one (a
    daily prompt with ``maturity_type="daily_prompt"``); any other tenor is
    projected through its date range, with the maturity type given.
    """
    kind = MaturityType(maturity_type) if maturity_type is not None else None
    if isinstance(tenor, YearMonth) and kind in (None, MaturityType.MONTHLY):
        return FuturesMaturity.monthly(tenor.year, tenor.month)
    if type(tenor) is date:
        return FuturesMaturity.daily(tenor, prompt=kind is MaturityType.DAILY_PROMPT)
    if kind is None:
        raise InvalidFuturesMaturityError(f"State the maturity type of tenor {tenor!r}")
    span = tenor_to_date_range(tenor)  # half-open: the end date is the day after the period
    start, end = span.start, span.end - timedelta(days=1)
    month = YearMonth(start.year, start.month)
    return FuturesMaturity(maturity_type=kind, start=start, end=end, contract_month=month)


@dataclass(frozen=True, slots=True, kw_only=True)
class MaturityTiming:
    """When a contract delivers and when it expires, kept separate.

    ``months_before_delivery`` is how many calendar months the expiry month
    precedes the delivery month (1 for crude; 0 when expiry falls in the
    delivery month; None if the lifecycle does not date expiry yet).
    """

    delivery_month: YearMonth | None
    expiry_date: date | None
    expiry_month: YearMonth | None

    @property
    def months_before_delivery(self) -> int | None:
        if self.delivery_month is None or self.expiry_month is None:
            return None
        return ((self.delivery_month.year - self.expiry_month.year) * 12
                + self.delivery_month.month - self.expiry_month.month)

    @property
    def expires_before_delivery_month(self) -> bool | None:
        months = self.months_before_delivery
        return None if months is None else months > 0


def maturity_timing(instrument) -> MaturityTiming:
    """Delivery month (from the maturity) and expiry (last trading day, else the expiry event)."""
    expiry = instrument.last_trading_date or instrument.event_date(ContractEventType.EXP)
    return MaturityTiming(delivery_month=instrument.maturity.contract_month, expiry_date=expiry,
                          expiry_month=YearMonth(expiry.year, expiry.month) if expiry else None)


def in_delivery_risk(instrument, on: date) -> bool:
    """True if a long holding could receive delivery from ``on``.

    Physically deliverable contracts are at risk from first notice day, or
    else from the start of delivery, or else from the last trading day.
    Cash-settled contracts never are.
    """
    if not instrument.settlement_terms.deliverable:
        return False
    delivery = instrument.delivery_terms
    start = (instrument.first_notice_date or (delivery.delivery_start if delivery else None)
             or instrument.last_trading_date)
    return start is not None and on >= start
