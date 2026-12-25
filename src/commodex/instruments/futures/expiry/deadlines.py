"""Expiry deadlines: what a holder must do, by when, and whether it was done.

A deadline is product configuration: a :class:`DeadlineRule` anchors on one
of the independent contract dates, shifts by business days, and closes at a
stated local time. Rules for a long holder and a short holder are kept
apart, because first notice can fall before last trade: a long must act
before notices begin while the contract still trades.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ....core.calendar.business_days import add_business_days
from ..base import FuturesHolding
from ..exceptions import FuturesValidationError
from .dates import ContractDate, ContractDates

__all__ = [
    "DEFAULT_DEADLINE_RULES",
    "Deadline",
    "DeadlineAction",
    "DeadlineRule",
    "DeadlineSide",
    "DeadlineState",
    "DeadlineStatus",
    "deadline_status",
    "deadlines_for",
    "outstanding_deadlines",
]


class DeadlineAction(StrEnum):
    CLOSE_LONG_BEFORE_NOTICE = "close_long_before_notice"
    DECLARE_INTENTION = "declare_intention"  # short's notice of intention to deliver
    LAST_TRADE = "last_trade"
    LAST_NOTICE = "last_notice"
    ELECT_SETTLEMENT = "elect_settlement"  # elective contracts
    DELIVERY_INSTRUCTIONS = "delivery_instructions"
    FINAL_PAYMENT = "final_payment"


class DeadlineSide(StrEnum):
    LONG = "long"
    SHORT = "short"
    BOTH = "both"


class DeadlineState(StrEnum):
    UPCOMING = "upcoming"
    DUE_TODAY = "due_today"
    MET = "met"
    MET_LATE = "met_late"
    MISSED = "missed"
    UNDATED = "undated"  # the anchoring date is not known; never treated as passed


@dataclass(frozen=True, slots=True, kw_only=True)
class DeadlineRule:
    """``action`` is due ``offset`` business days from ``anchor``, at ``cutoff`` local time."""

    action: DeadlineAction
    anchor: ContractDate
    side: DeadlineSide = DeadlineSide.BOTH
    offset: int = 0
    cutoff: time = time(23, 59, 59)
    timezone: str = "UTC"
    deliverable_only: bool = False
    source: str = "product configuration"

    def __post_init__(self):
        object.__setattr__(self, "action", DeadlineAction(self.action))
        object.__setattr__(self, "anchor", ContractDate(self.anchor))
        object.__setattr__(self, "side", DeadlineSide(self.side))
        if type(self.offset) is not int:
            raise FuturesValidationError("offset is a whole number of business days")
        if not isinstance(self.cutoff, time) or self.cutoff.tzinfo is not None:
            raise FuturesValidationError("cutoff is a local time without a timezone; give the zone separately")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise FuturesValidationError(f"Unknown timezone {self.timezone!r}") from error
        if not isinstance(self.source, str) or not self.source.strip():
            raise FuturesValidationError("A deadline names its source")


# Typical patterns. Override per product: none of these is an exchange rule.
DEFAULT_DEADLINE_RULES: tuple[DeadlineRule, ...] = (
    DeadlineRule(action=DeadlineAction.CLOSE_LONG_BEFORE_NOTICE, anchor=ContractDate.FIRST_NOTICE, offset=-1,
                 side=DeadlineSide.LONG, deliverable_only=True, source="indicative market practice"),
    DeadlineRule(action=DeadlineAction.DECLARE_INTENTION, anchor=ContractDate.LAST_NOTICE, side=DeadlineSide.SHORT,
                 deliverable_only=True, source="indicative market practice"),
    DeadlineRule(action=DeadlineAction.LAST_TRADE, anchor=ContractDate.LAST_TRADE, side=DeadlineSide.BOTH,
                 source="indicative market practice"),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Deadline:
    instrument_id: str
    action: DeadlineAction
    side: DeadlineSide
    due_date: date | None
    due_at: datetime | None  # None when the anchor date is unknown
    anchor: ContractDate
    source: str

    @property
    def dated(self) -> bool:
        return self.due_at is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class DeadlineStatus:
    deadline: Deadline
    state: DeadlineState
    as_of: datetime
    completed_at: datetime | None = None

    @property
    def needs_action(self) -> bool:
        return self.state in (DeadlineState.UPCOMING, DeadlineState.DUE_TODAY)


def deadlines_for(dates: ContractDates, rules: Iterable[DeadlineRule] = DEFAULT_DEADLINE_RULES, *,
                  deliverable: bool = True, calendar=None) -> tuple[Deadline, ...]:
    """The deadlines ``rules`` give for one contract, in due order (undated ones last)."""
    if not isinstance(dates, ContractDates):
        raise FuturesValidationError("Expected ContractDates")
    found = []
    for rule in rules:
        if not isinstance(rule, DeadlineRule):
            raise FuturesValidationError("Expected DeadlineRule records")
        if rule.deliverable_only and not deliverable:
            continue
        anchor = dates.get(rule.anchor)
        due_date = due_at = None
        if anchor is not None:
            due_date = add_business_days(anchor, rule.offset, calendar) if rule.offset else anchor
            due_at = datetime.combine(due_date, rule.cutoff, tzinfo=ZoneInfo(rule.timezone))
        found.append(Deadline(instrument_id=dates.instrument_id, action=rule.action, side=rule.side,
                              due_date=due_date, due_at=due_at, anchor=rule.anchor, source=rule.source))
    return tuple(sorted(found, key=lambda d: (d.due_at is None, d.due_at or datetime.min.replace(tzinfo=ZoneInfo(
        "UTC")), d.action.value)))


def deadline_status(deadline: Deadline, at: datetime, *, completed_at: datetime | None = None) -> DeadlineStatus:
    """Whether ``deadline`` is upcoming, due today, met (possibly late) or missed at ``at``."""
    if at.utcoffset() is None or (completed_at is not None and completed_at.utcoffset() is None):
        raise FuturesValidationError("Times must be timezone-aware")
    if completed_at is not None and completed_at > at:
        completed_at = None  # not yet known at ``at``
    if deadline.due_at is None:
        state = DeadlineState.UNDATED
    elif completed_at is not None:
        state = DeadlineState.MET if completed_at <= deadline.due_at else DeadlineState.MET_LATE
    elif at > deadline.due_at:
        state = DeadlineState.MISSED
    elif at.astimezone(deadline.due_at.tzinfo).date() == deadline.due_at.date():
        state = DeadlineState.DUE_TODAY
    else:
        state = DeadlineState.UPCOMING
    return DeadlineStatus(deadline=deadline, state=state, as_of=at, completed_at=completed_at)


def outstanding_deadlines(holding: FuturesHolding, deadlines: Iterable[Deadline], at: datetime, *,
                          completed: dict[DeadlineAction, datetime] | None = None) -> tuple[DeadlineStatus, ...]:
    """The deadlines that apply to the sides ``holding`` holds, with their status at ``at``.

    A flat holding has none. Undated deadlines are included so they are seen.
    """
    completed = completed or {}
    sides = {DeadlineSide.BOTH}
    if holding.long_contracts:
        sides.add(DeadlineSide.LONG)
    if holding.short_contracts:
        sides.add(DeadlineSide.SHORT)
    if sides == {DeadlineSide.BOTH}:
        return ()
    return tuple(deadline_status(d, at, completed_at=completed.get(d.action)) for d in deadlines
                 if d.side in sides and str(d.instrument_id) == str(holding.instrument.instrument_id))
