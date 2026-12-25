"""The ten expiry-related dates of a listed contract, each kept independent.

Every date is read from the contract's own lifecycle. None is derived from
another: an exchange that publishes first notice two days before last trade
gets exactly that, and a long holder can then be assigned while the
contract still trades. Missing dates stay missing; nothing is filled in.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from types import MappingProxyType

from ....core.calendar.lifecycle.enums import ContractEventType as E
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError

__all__ = [
    "ContractDate",
    "ContractDates",
    "ContractPhase",
    "DateIssue",
    "contract_dates",
]


class ContractDate(StrEnum):
    FIRST_TRADE = "first_trade"
    FIRST_POSITION = "first_position"
    FIRST_NOTICE = "first_notice"
    LAST_TRADE = "last_trade"
    LAST_NOTICE = "last_notice"
    EXPIRY = "expiry"
    FINAL_FIXING = "final_fixing"
    FIRST_DELIVERY = "first_delivery"
    LAST_DELIVERY = "last_delivery"
    FINAL_PAYMENT = "final_payment"


# (lifecycle event codes in order of preference, take the earliest or latest occurrence)
_SOURCES: Mapping[ContractDate, tuple[tuple[E, ...], str]] = {
    ContractDate.FIRST_TRADE: ((E.FTD,), "first"),
    ContractDate.FIRST_POSITION: ((E.FPD,), "first"),
    ContractDate.FIRST_NOTICE: ((E.FND,), "first"),
    ContractDate.LAST_TRADE: ((E.LTD,), "last"),
    ContractDate.LAST_NOTICE: ((E.LND,), "last"),
    ContractDate.EXPIRY: ((E.EXP,), "last"),
    ContractDate.FINAL_FIXING: ((E.FIX_END, E.FIX, E.AVG_END), "last"),
    ContractDate.FIRST_DELIVERY: ((E.FDD, E.DEL_START), "first"),
    ContractDate.LAST_DELIVERY: ((E.LDD, E.DEL_END), "last"),
    ContractDate.FINAL_PAYMENT: ((E.FINAL_PAY, E.PAY), "last"),
}

# Orderings that no contract can break. Notice against last trade is deliberately absent.
_ORDER = (
    (ContractDate.FIRST_TRADE, ContractDate.LAST_TRADE),
    (ContractDate.FIRST_POSITION, ContractDate.LAST_NOTICE),
    (ContractDate.FIRST_NOTICE, ContractDate.LAST_NOTICE),
    (ContractDate.FIRST_DELIVERY, ContractDate.LAST_DELIVERY),
    (ContractDate.FIRST_TRADE, ContractDate.EXPIRY),
    (ContractDate.FIRST_TRADE, ContractDate.FIRST_NOTICE),
)


class ContractPhase(StrEnum):
    BEFORE_TRADING = "before_trading"
    TRADING = "trading"
    TRADING_IN_NOTICE = "trading_in_notice"  # still trades, but longs can be assigned
    NOTICE = "notice"  # trading over, notices still being issued
    AWAITING_DELIVERY = "awaiting_delivery"
    DELIVERY = "delivery"
    AWAITING_SETTLEMENT = "awaiting_settlement"  # final price, payment or expiry still to come
    COMPLETE = "complete"
    UNDETERMINED = "undetermined"  # a date the question needs is not known


@dataclass(frozen=True, slots=True, kw_only=True)
class DateIssue:
    earlier: ContractDate
    later: ContractDate
    message: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractDates:
    """The independent dates of one listed contract, with the lifecycle event each came from."""

    instrument_id: str
    dates: Mapping[ContractDate, date] = field(default_factory=dict)
    sources: Mapping[ContractDate, str] = field(default_factory=dict)  # lifecycle event code used

    def __post_init__(self):
        dates = {ContractDate(k): v for k, v in self.dates.items()}
        for key, value in dates.items():
            if type(value) is not date:
                raise FuturesValidationError(f"{key.value} must be a date")
        sources = {ContractDate(k): str(v) for k, v in self.sources.items()}
        if set(sources) - set(dates):
            raise FuturesValidationError("A source is given for a date that is not")
        object.__setattr__(self, "dates", MappingProxyType(dates))
        object.__setattr__(self, "sources", MappingProxyType(sources))

    def get(self, which: ContractDate | str) -> date | None:
        return self.dates.get(ContractDate(which))

    def __getattr__(self, name):
        try:
            return self.dates.get(ContractDate(name))
        except ValueError:
            raise AttributeError(name) from None

    def missing(self) -> tuple[ContractDate, ...]:
        return tuple(d for d in ContractDate if d not in self.dates)

    def issues(self) -> tuple[DateIssue, ...]:
        """Orderings no contract can have, such as last delivery before first delivery."""
        found = []
        for earlier, later in _ORDER:
            a, b = self.dates.get(earlier), self.dates.get(later)
            if a is not None and b is not None and b < a:
                found.append(DateIssue(earlier=earlier, later=later,
                                       message=f"{later.value} {b} falls before {earlier.value} {a}"))
        return tuple(found)

    # ---- questions

    @property
    def notice_before_last_trade(self) -> bool | None:
        """True when first notice falls on or before last trade; None if either is unknown."""
        notice, last = self.dates.get(ContractDate.FIRST_NOTICE), self.dates.get(ContractDate.LAST_TRADE)
        if notice is None or last is None:
            return None
        return notice <= last

    def assignable_while_trading(self, on: date) -> bool | None:
        """True if on ``on`` the contract still trades and a long holder can already be assigned."""
        notice, last = self.dates.get(ContractDate.FIRST_NOTICE), self.dates.get(ContractDate.LAST_TRADE)
        if last is None:
            return None
        if notice is None:
            return False
        return notice <= on <= last

    def delivery_risk(self, on: date) -> bool | None:
        """True from first notice (or first position, if earlier) until notices end."""
        starts = [d for d in (self.dates.get(ContractDate.FIRST_POSITION), self.dates.get(ContractDate.FIRST_NOTICE))
                  if d is not None]
        if not starts:
            return None
        if on < min(starts):
            return False
        end = self.dates.get(ContractDate.LAST_NOTICE) or self.dates.get(ContractDate.LAST_DELIVERY)
        return end is None or on <= end

    def phase(self, on: date) -> ContractPhase:
        """Where the contract stands on ``on``. Unknown dates give UNDETERMINED rather than a guess."""
        d = self.dates.get
        first_trade, last_trade = d(ContractDate.FIRST_TRADE), d(ContractDate.LAST_TRADE)
        if first_trade is not None and on < first_trade:
            return ContractPhase.BEFORE_TRADING
        if last_trade is None:
            return ContractPhase.UNDETERMINED
        notice = d(ContractDate.FIRST_NOTICE)
        if on <= last_trade:
            return ContractPhase.TRADING_IN_NOTICE if notice is not None and notice <= on else ContractPhase.TRADING
        last_notice = d(ContractDate.LAST_NOTICE)
        if last_notice is not None and on <= last_notice:
            return ContractPhase.NOTICE
        first_delivery, last_delivery = d(ContractDate.FIRST_DELIVERY), d(ContractDate.LAST_DELIVERY)
        if first_delivery is not None and on < first_delivery:
            return ContractPhase.AWAITING_DELIVERY
        if first_delivery is not None and (last_delivery is None or on <= last_delivery):
            return ContractPhase.DELIVERY
        ends = [x for x in (d(ContractDate.FINAL_PAYMENT), d(ContractDate.EXPIRY), last_delivery) if x is not None]
        if not ends:
            return ContractPhase.UNDETERMINED
        return ContractPhase.AWAITING_SETTLEMENT if on <= max(ends) else ContractPhase.COMPLETE


def contract_dates(instrument: FuturesInstrument, *, strict: bool = True) -> ContractDates:
    """Read the ten dates from ``instrument``'s lifecycle.

    With ``strict`` an impossible ordering raises; otherwise it is left for
    :meth:`ContractDates.issues` to report.
    """
    if not isinstance(instrument, FuturesInstrument):
        raise FuturesValidationError("Expected a listed FuturesInstrument")
    dates, sources = {}, {}
    for which, (codes, pick) in _SOURCES.items():
        for code in codes:
            found = instrument.event_dates(code)
            if found:
                dates[which] = found[0] if pick == "first" else found[-1]
                sources[which] = code.value
                break
    result = ContractDates(instrument_id=str(instrument.instrument_id), dates=dates, sources=sources)
    if strict and result.issues():
        raise FuturesValidationError(f"{instrument.instrument_id}: " + "; ".join(i.message for i in result.issues()))
    return result
