"""Intraday variation calls.

An intraday call is part of the day's variation, not an extra payment. The
day is split at each call's mark price: the call settles the move from the
prior price to the mark on the holding and fills up to the call; the
end-of-day payment is the remainder, from the last mark to the settlement
price. The pieces add up to exactly the day's variation, and every piece is
struck by the shared engine.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ..exceptions import FuturesValidationError
from ..types import exact_decimal
from .daily import PeriodFill

__all__ = [
    "IntradayCall",
    "VariationSegment",
    "split_period",
    "supplied_difference",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class IntradayCall:
    """A clearing house intraday call at a mark price.

    ``supplied_amount`` is the clearing house's own figure, if given; it is
    compared with the struck amount and any difference is reported, never
    silently used.
    """

    call_id: str
    session: date
    called_at: datetime
    mark_price: Decimal
    payment_date: date | None = None
    published_at: datetime | None = None
    received_at: datetime | None = None
    supplied_amount: Decimal | None = None

    def __post_init__(self):
        if not isinstance(self.called_at, datetime) or self.called_at.utcoffset() is None:
            raise FuturesValidationError("called_at must be a timezone-aware datetime")
        object.__setattr__(self, "mark_price", exact_decimal(self.mark_price, "mark_price"))
        if self.supplied_amount is not None:
            object.__setattr__(self, "supplied_amount", exact_decimal(self.supplied_amount, "supplied_amount"))
        if self.received_at is not None and self.published_at is not None and self.received_at < self.published_at:
            raise FuturesValidationError("A call cannot be received before it is published")


@dataclass(frozen=True, slots=True, kw_only=True)
class VariationSegment:
    """One piece of a day: opening holding, prices at each end and the fills inside it."""

    label: str
    opening: int
    prior_price: Decimal | None
    end_price: Decimal
    fills: tuple[PeriodFill, ...]
    call: IntradayCall | None  # None for the end-of-day remainder

    @property
    def closing(self) -> int:
        return self.opening + sum(f.contracts for f in self.fills)


def split_period(*, opening: int, prior_price, settlement_price, fills: Sequence[PeriodFill],
                 calls: Iterable[IntradayCall] = ()) -> tuple[VariationSegment, ...]:
    """Split a period at its intraday calls; the last segment is the end-of-day remainder."""
    calls = sorted(calls, key=lambda c: c.called_at)
    if any(f.at is None for f in fills) and calls:
        raise FuturesValidationError("Fills need execution times to be split at intraday calls")
    segments = []
    remaining = list(fills)
    position, prior = opening, prior_price
    for call in calls:
        inside = [f for f in remaining if f.at <= call.called_at]
        remaining = [f for f in remaining if f.at > call.called_at]
        segment = VariationSegment(label=call.call_id, opening=position, prior_price=prior,
                                   end_price=call.mark_price, fills=tuple(inside), call=call)
        segments.append(segment)
        position, prior = segment.closing, call.mark_price
    segments.append(VariationSegment(label="EOD", opening=position, prior_price=prior,
                                     end_price=exact_decimal(settlement_price, "settlement_price"),
                                     fills=tuple(remaining), call=None))
    return tuple(segments)


def supplied_difference(segment: VariationSegment, struck: Decimal) -> Decimal | None:
    """Clearing house figure minus the struck amount, for a call that supplied one."""
    if segment.call is None or segment.call.supplied_amount is None:
        return None
    return segment.call.supplied_amount - struck
