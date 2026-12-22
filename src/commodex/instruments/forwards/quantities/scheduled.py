"""Monthly and seasonal quantity schedules: a contracted amount per dated period.

Each entry is an absolute amount for ``[start, end)`` (dates, end exclusive).
Entries never overlap and share one unit, so the schedule total is the
contract total. A per-day or per-hour rate is only ever derived from an
entry's amount and length (:meth:`ScheduleEntry.daily_rate`), never stored in
its place.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .fixed import FlowRate, QuantityAmount

__all__ = [
    "QuantitySchedule",
    "ScheduleEntry",
    "monthly_schedule",
    "seasonal_schedule",
]


@dataclass(frozen=True, slots=True)
class ScheduleEntry:
    label: str
    start: date
    end: date
    amount: QuantityAmount

    def __post_init__(self):
        object.__setattr__(self, "label", _text(self.label, "label"))
        if not isinstance(self.start, date) or not isinstance(self.end, date) or self.end <= self.start:
            raise ForwardValidationError("A schedule entry needs dates with end after start")
        if not isinstance(self.amount, QuantityAmount) or self.amount.magnitude < 0:
            raise ForwardValidationError("A schedule entry needs a non-negative QuantityAmount")

    @property
    def days(self) -> int:
        return (self.end - self.start).days

    def covers(self, day: date) -> bool:
        return self.start <= day < self.end

    def daily_rate(self) -> FlowRate:
        """The even daily rate implied by this entry's amount over its days."""
        return FlowRate.implied(self.amount, timedelta(days=self.days), per="day")


@dataclass(frozen=True, slots=True)
class QuantitySchedule:
    entries: tuple[ScheduleEntry, ...]

    def __post_init__(self):
        entries = tuple(sorted(self.entries, key=lambda e: e.start))
        if not entries or not all(isinstance(e, ScheduleEntry) for e in entries):
            raise ForwardValidationError("A quantity schedule needs ScheduleEntry records")
        if len({e.amount.unit for e in entries}) != 1:
            raise ForwardValidationError("Schedule entries must share one unit")
        if len({e.label for e in entries}) != len(entries):
            raise ForwardValidationError("Schedule entry labels must be unique")
        for before, after in itertools.pairwise(entries):
            if after.start < before.end:
                raise ForwardValidationError(f"Schedule entries {before.label} and {after.label} overlap")
        object.__setattr__(self, "entries", entries)

    @property
    def unit(self) -> str:
        return self.entries[0].amount.unit

    @property
    def total(self) -> QuantityAmount:
        total = QuantityAmount.zero(self.unit)
        for entry in self.entries:
            total = total + entry.amount
        return total

    def entry(self, label: str) -> ScheduleEntry:
        for entry in self.entries:
            if entry.label == label:
                return entry
        raise ForwardValidationError(f"No schedule entry {label!r}")

    def entry_for(self, day: date) -> ScheduleEntry | None:
        return next((e for e in self.entries if e.covers(day)), None)

    def amounts(self) -> dict[str, QuantityAmount]:
        return {e.label: e.amount for e in self.entries}

    def gaps(self) -> tuple[tuple[date, date], ...]:
        """Uncovered date ranges between the first and last entry."""
        return tuple((a.end, b.start) for a, b in zip(self.entries, self.entries[1:], strict=False)
                     if b.start > a.end)


def _month_end(year: int, month: int) -> date:
    return date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)


def monthly_schedule(amounts: Mapping[tuple[int, int], object], unit: str) -> QuantitySchedule:
    """One entry per ``(year, month)`` key, labelled ``YYYY-MM``."""
    entries = []
    for (year, month), amount in amounts.items():
        if not 1 <= month <= 12:
            raise ForwardValidationError(f"Invalid month {month}")
        if not isinstance(amount, QuantityAmount):
            amount = QuantityAmount(amount, unit)
        if amount.unit != unit:
            raise ForwardValidationError(f"Entry {year}-{month:02d} is not in {unit}")
        entries.append(ScheduleEntry(f"{year:04d}-{month:02d}", date(year, month, 1), _month_end(year, month), amount))
    return QuantitySchedule(tuple(entries))


def seasonal_schedule(seasons: Sequence[tuple[str, date, date, object]] | Iterable, unit: str) -> QuantitySchedule:
    """Entries from ``(label, start, end_exclusive, amount)``, e.g. ``("Winter-27", ...)``."""
    entries = []
    for label, start, end, amount in seasons:
        if not isinstance(amount, QuantityAmount):
            amount = QuantityAmount(amount, unit)
        if amount.unit != unit:
            raise ForwardValidationError(f"Season {label} is not in {unit}")
        entries.append(ScheduleEntry(label, start, end, amount))
    return QuantitySchedule(tuple(entries))
