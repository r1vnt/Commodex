"""Metered quantities: actual measured delivery, with corrections kept as revisions.

A reading covers one interval. A correction is a new reading that names the
reading it ``supersedes``; the original stays in the history. Readings are
known from ``recorded_at``, so an ``as_of`` view reproduces what was known
then. Uncovered time is reported as a gap and never filled with zero.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.types import TimeInterval
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .fixed import QuantityAmount

__all__ = [
    "MeterReading",
    "MeteredQuantity",
    "metered_quantity",
]


@dataclass(frozen=True, slots=True)
class MeterReading:
    reading_id: str
    interval: TimeInterval
    quantity: QuantityAmount
    recorded_at: datetime
    supersedes: str | None = None
    estimated: bool = False
    source: str = ""

    def __post_init__(self):
        object.__setattr__(self, "reading_id", _text(self.reading_id, "reading_id"))
        if not isinstance(self.interval, TimeInterval):
            raise ForwardValidationError("A meter reading needs a TimeInterval")
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude < 0:
            raise ForwardValidationError("A meter reading needs a non-negative QuantityAmount")
        if not isinstance(self.recorded_at, datetime) or self.recorded_at.tzinfo is None:
            raise ForwardValidationError("recorded_at must be a timezone-aware datetime")


@dataclass(frozen=True, slots=True)
class MeteredQuantity:
    """Current readings (latest correction of each), and every reading known at ``as_of``."""

    readings: tuple[MeterReading, ...]
    history: tuple[MeterReading, ...]
    unit: str
    as_of: datetime | None = None

    @property
    def total(self) -> QuantityAmount:
        total = QuantityAmount.zero(self.unit)
        for reading in self.readings:
            total = total + reading.quantity
        return total

    @property
    def estimated_total(self) -> QuantityAmount:
        total = QuantityAmount.zero(self.unit)
        for reading in self.readings:
            if reading.estimated:
                total = total + reading.quantity
        return total

    @property
    def is_estimated(self) -> bool:
        return any(r.estimated for r in self.readings)

    def by_day(self) -> dict[date, QuantityAmount]:
        days: dict[date, QuantityAmount] = {}
        for reading in self.readings:
            day = reading.interval.start.value.date()
            days[day] = days.get(day, QuantityAmount.zero(self.unit)) + reading.quantity
        return days

    def corrections_of(self, reading_id: str) -> tuple[MeterReading, ...]:
        """The chain of readings that replaced ``reading_id``, oldest first."""
        chain, current = [], reading_id
        while True:
            nxt = next((r for r in self.history if r.supersedes == current), None)
            if nxt is None:
                return tuple(chain)
            chain.append(nxt)
            current = nxt.reading_id

    def gaps(self, within: TimeInterval) -> tuple[TimeInterval, ...]:
        """Parts of ``within`` with no current reading."""
        start, end = within.start.value, within.end.value
        gaps, cursor = [], start
        for reading in self.readings:
            r_start, r_end = reading.interval.start.value, reading.interval.end.value
            if r_end <= cursor or r_start >= end:
                continue
            if r_start > cursor:
                gaps.append(TimeInterval(cursor, r_start))
            cursor = max(cursor, r_end)
        if cursor < end:
            gaps.append(TimeInterval(cursor, end))
        return tuple(gaps)


def metered_quantity(readings: Iterable[MeterReading], *, as_of: datetime | None = None) -> MeteredQuantity:
    """Current metered readings: each reading not yet superseded, as known at ``as_of``."""
    if as_of is not None and (not isinstance(as_of, datetime) or as_of.tzinfo is None):
        raise ForwardValidationError("as_of must be a timezone-aware datetime")
    history = tuple(sorted((r for r in readings if as_of is None or r.recorded_at <= as_of),
                           key=lambda r: (r.recorded_at, r.reading_id)))
    if not history:
        raise ForwardValidationError("No meter readings are known")
    ids = {r.reading_id for r in history}
    if len(ids) != len(history):
        raise ForwardValidationError("Meter reading ids must be unique")
    units = {r.quantity.unit for r in history}
    if len(units) != 1:
        raise ForwardValidationError("Meter readings must share one unit")
    superseded = set()
    for reading in history:
        if reading.supersedes is not None:
            if reading.supersedes not in ids:
                raise ForwardValidationError(f"Reading {reading.reading_id} corrects unknown reading {reading.supersedes}")
            if reading.supersedes in superseded:
                raise ForwardValidationError(f"Reading {reading.supersedes} is corrected twice")
            superseded.add(reading.supersedes)
    current = sorted((r for r in history if r.reading_id not in superseded), key=lambda r: r.interval.start.value)
    for before, after in itertools.pairwise(current):
        if after.interval.start.value < before.interval.end.value:
            raise ForwardValidationError(
                f"Readings {before.reading_id} and {after.reading_id} overlap: one must supersede the other")
    return MeteredQuantity(tuple(current), history, units.pop(), as_of)
