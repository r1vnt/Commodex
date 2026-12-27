"""Rates and their resolved period totals.

A rate-based volume (5,000 MMBtu a day, 25 MW) is stored as the rate and
resolved per period into a total: rate x the period's qualifying count. Both
are kept on the period, so a leap year changes February's total, never the
rate.

Counts are calendar days, business days, or hours. Hours come from the leg's
:class:`~..schedules.periods.DayBoundary` and are the hours actually in the
period (23 or 25 on a clock-change day). :class:`EligibleHours` narrows them
to the hours the contract covers, such as weekday peak hours. Its hours,
weekdays and business-day rule are the contract's: no market's peak
definition is assumed.

A money notional (return and financing legs) resolves to an amount of money,
not a physical quantity; :attr:`QuantityResolution.physical_quantity` is
None for it, so exposure reports cannot mistake it for a volume.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, timedelta
from decimal import Decimal
from itertools import pairwise

from ....core.calendar import business_days as bd
from ..enums import RateBasis
from ..exceptions import InvalidSwapQuantityError

__all__ = ["EligibleHours", "QuantityResolution", "count_days", "count_hours"]

_HOUR = timedelta(hours=1)


@dataclass(frozen=True, slots=True, kw_only=True)
class EligibleHours:
    """The delivery hours a rate per hour applies to.

    ``hours`` are local clock ranges ``[start, end)`` on a 24-hour clock (e.g.
    ``((8, 20),)`` for 08:00-20:00). ``weekdays`` are the delivery days covered
    (0 Monday to 6 Sunday). ``business_days_only`` also drops the leg
    calendar's holidays. A day is the delivery day the hour belongs to under
    the leg's day boundary, not the clock date.
    """

    name: str
    hours: tuple[tuple[int, int], ...] = ((0, 24),)
    weekdays: frozenset[int] = frozenset(range(7))
    business_days_only: bool = False

    def __post_init__(self):
        if not self.name:
            raise InvalidSwapQuantityError("Eligible hours have a name, e.g. the contract's peak definition")
        hours = tuple(tuple(r) for r in self.hours)
        if not hours or any(len(r) != 2 or not 0 <= r[0] < r[1] <= 24 for r in hours):
            raise InvalidSwapQuantityError("hours are (start, end) ranges with 0 <= start < end <= 24")
        ordered = sorted(hours)
        if any(a[1] > b[0] for a, b in pairwise(ordered)):
            raise InvalidSwapQuantityError("Eligible hour ranges overlap")
        object.__setattr__(self, "hours", tuple(ordered))
        weekdays = frozenset(self.weekdays)
        if not weekdays or not weekdays <= set(range(7)):
            raise InvalidSwapQuantityError("weekdays are numbers 0 (Monday) to 6 (Sunday)")
        object.__setattr__(self, "weekdays", weekdays)

    def covers(self, delivery_day: date, local_hour: int, calendar=None) -> bool:
        if delivery_day.weekday() not in self.weekdays:
            return False
        if self.business_days_only and not bd.is_business_day(delivery_day, calendar):
            return False
        return any(start <= local_hour < end for start, end in self.hours)


def count_days(basis: RateBasis, start: date, end: date, calendar=None) -> int:
    """Calendar or business days in ``[start, end]``."""
    days = (end - start).days + 1
    if basis is RateBasis.CALENDAR_DAYS:
        return days
    if basis is RateBasis.BUSINESS_DAYS:
        return sum(1 for i in range(days) if bd.is_business_day(start + timedelta(days=i), calendar))
    raise InvalidSwapQuantityError(f"{basis} is not a day count")


def count_hours(boundary, start: date, end: date, eligible: EligibleHours | None = None, calendar=None) -> Decimal:
    """Delivery hours in days ``[start, end]`` under ``boundary``, optionally only the ``eligible`` ones."""
    if boundary is None:
        raise InvalidSwapQuantityError("Counting hours needs the leg's day boundary")
    if eligible is None:
        return boundary.hours(start, end)
    window_start, window_end = boundary.window(start, end)
    zone, day_start = window_start.tzinfo, boundary.start
    moment, finish, count = window_start.astimezone(UTC), window_end.astimezone(UTC), 0
    offset = timedelta(hours=day_start.hour, minutes=day_start.minute)
    while moment < finish:
        local = moment.astimezone(zone)
        delivery_day = (local.replace(tzinfo=None) - offset).date()
        if eligible.covers(delivery_day, local.hour, calendar):
            count += 1
        moment += _HOUR
    return Decimal(count)


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityResolution:
    """One period's quantity: the resolved total, and the rate and count it came from.

    ``total`` is None while the quantity is unknown (production not yet
    reported); ``missing`` then names what is needed.
    """

    unit: str
    total: Decimal | None
    rate: Decimal | None = None
    basis: RateBasis | None = None
    count: Decimal | None = None
    notional: bool = False
    missing: tuple[str, ...] = ()

    @property
    def physical_quantity(self) -> Decimal | None:
        """The physical quantity, or None for a money notional (which has none)."""
        return None if self.notional else self.total

    @property
    def known(self) -> bool:
        return self.total is not None
