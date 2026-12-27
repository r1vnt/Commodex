"""Swap period records, seasons and delivery-day boundaries.

A leg's schedule produces one :class:`SchedulePeriod` per calculation period.
Each period keeps its dates apart, because they answer different questions:

* **calculation** start and end: the days the quantity and accrual cover;
* **pricing** start and end: the window whose fixings set the price, which
  may be lagged or shorter than the calculation period;
* each **fixing date** expected in the pricing window;
* the **determination date**, when the amount can first be known;
* the **payment date**, after the payment lag and calendar adjustment;
* the **notice date**, where the agreement requires an invoice or notice.

All dates are inclusive. Frequencies are the shared engine's (daily, weekly,
monthly, quarterly, annual, once, or custom dates) plus :class:`SeasonCycle`
for seasonal periods such as summer and winter.

A :class:`DayBoundary` says when a delivery day starts. Calendar months are
midnight to midnight; a gas day may run from 06:00 local time to 06:00 the
next day, and power counts the hours actually in the period, so a day with a
clock change has 23 or 25. The boundary is configuration: no market's hours
are assumed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..exceptions import InvalidSwapScheduleError

__all__ = ["WEEKENDS_ONLY", "DayBoundary", "SchedulePeriod", "Season", "SeasonCycle", "calendar_identity"]

WEEKENDS_ONLY = "weekends_only"  # the identity of "no calendar": only weekends are closed


def calendar_identity(calendar) -> str:
    """A stable name for a business-day calendar: its id, or its type and a digest of its closed days."""
    if calendar is None:
        return WEEKENDS_ONLY
    for attribute in ("calendar_id", "id", "name"):
        value = getattr(calendar, attribute, None)
        if isinstance(value, str) and value:
            return value
    import hashlib
    import json

    closed = sorted(str(d) for name in ("holidays", "closures", "working_days")
                    for d in (getattr(calendar, name, None) or ()))
    digest = hashlib.sha256(json.dumps([str(getattr(calendar, "weekmask", "")), closed]).encode()).hexdigest()
    return f"{type(calendar).__qualname__}:{digest[:16]}"


@dataclass(frozen=True, slots=True, kw_only=True)
class DayBoundary:
    """When each delivery day starts, in which time zone.

    ``start`` is the local time the day begins: midnight for calendar days, the
    gas-day start for gas. A day named D runs from D at ``start`` to D + 1 at
    ``start``.
    """

    name: str
    timezone: str
    start: time = time(0)

    def __post_init__(self):
        if not self.name:
            raise InvalidSwapScheduleError("A day boundary has a name")
        if not isinstance(self.start, time) or self.start.tzinfo is not None:
            raise InvalidSwapScheduleError("start is a local time without a time zone")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
            raise InvalidSwapScheduleError(f"Unknown time zone {self.timezone!r}") from exc

    @classmethod
    def calendar_day(cls, timezone: str = "UTC") -> DayBoundary:
        return cls(name="calendar_day", timezone=timezone)

    @classmethod
    def gas_day(cls, *, start_hour: int, timezone: str) -> DayBoundary:
        """A gas day starting at ``start_hour`` local time; the hour is the contract's, not assumed."""
        return cls(name="gas_day", timezone=timezone, start=time(start_hour))

    @classmethod
    def power_day(cls, *, timezone: str) -> DayBoundary:
        return cls(name="power_day", timezone=timezone)

    def window(self, first_day: date, last_day: date) -> tuple[datetime, datetime]:
        """The delivery window of days ``first_day`` to ``last_day``: aware start, exclusive aware end."""
        zone = ZoneInfo(self.timezone)
        start = datetime.combine(first_day, self.start, zone)
        end = datetime.combine(last_day + timedelta(days=1), self.start, zone)
        return start, end

    def hours(self, first_day: date, last_day: date) -> Decimal:
        """The hours actually delivered: 23 or 25 on a clock-change day."""
        start, end = self.window(first_day, last_day)
        seconds = (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds()
        return Decimal(int(seconds)) / 3600


@dataclass(frozen=True, slots=True, kw_only=True)
class Season:
    """A season starting each year on ``start_month``/``start_day`` and running to the next season."""

    name: str
    start_month: int
    start_day: int = 1

    def __post_init__(self):
        if not self.name:
            raise InvalidSwapScheduleError("A season has a name")
        try:
            date(2001, self.start_month, self.start_day)  # a non-leap year: 29 Feb is not a valid start
        except (TypeError, ValueError) as exc:
            raise InvalidSwapScheduleError(f"Season {self.name} starts on an invalid day") from exc

    def start_in(self, year: int) -> date:
        return date(year, self.start_month, self.start_day)


@dataclass(frozen=True, slots=True, kw_only=True)
class SeasonCycle:
    """Seasons that follow each other through the year, e.g. summer from April and winter from October.

    The seasons are the contract's; :meth:`summer_winter` only spares typing
    the two-season case and still needs both start months.
    """

    seasons: tuple[Season, ...]

    def __post_init__(self):
        seasons = tuple(sorted(self.seasons, key=lambda s: (s.start_month, s.start_day)))
        if len(seasons) < 2 or not all(isinstance(s, Season) for s in seasons):
            raise InvalidSwapScheduleError("A season cycle has at least two Season records")
        starts = [(s.start_month, s.start_day) for s in seasons]
        if len(set(starts)) != len(starts):
            raise InvalidSwapScheduleError("Two seasons start on the same day")
        if len({s.name for s in seasons}) != len(seasons):
            raise InvalidSwapScheduleError("Two seasons share one name")
        object.__setattr__(self, "seasons", seasons)

    @classmethod
    def summer_winter(cls, *, summer_start_month: int, winter_start_month: int) -> SeasonCycle:
        return cls(seasons=(Season(name="summer", start_month=summer_start_month),
                            Season(name="winter", start_month=winter_start_month)))

    @property
    def frequency_name(self) -> str:
        return "seasonal"

    def boundaries(self, start: date, end_exclusive: date) -> list[tuple[date, str]]:
        """Every season start strictly inside ``(start, end_exclusive)``, with the season it starts."""
        result = []
        for year in range(start.year, end_exclusive.year + 1):
            for season in self.seasons:
                day = season.start_in(year)
                if start < day < end_exclusive:
                    result.append((day, season.name))
        return sorted(result)

    def season_of(self, day: date) -> str:
        """The season ``day`` falls in."""
        current = self.seasons[-1].name  # before the first start of the year: last year's final season
        for season in self.seasons:
            if (day.month, day.day) >= (season.start_month, season.start_day):
                current = season.name
        return current


@dataclass(frozen=True, slots=True, kw_only=True)
class SchedulePeriod:
    """One calculation period of a leg, with each of its dates kept separately (all inclusive)."""

    index: int
    calculation_start: date
    calculation_end: date
    payment_date: date
    unadjusted_payment_date: date
    determination_date: date
    pricing_start: date | None = None
    pricing_end: date | None = None
    fixing_dates: tuple[date, ...] = ()
    notice_date: date | None = None
    is_stub: bool = False
    stub_position: str | None = None
    label: str | None = None
    delivery_start: datetime | None = None
    delivery_end: datetime | None = None  # exclusive
    delivery_hours: Decimal | None = None
    year_fraction: Decimal | None = None
    fixing_calendar: str | None = None  # identity of the calendar the fixing dates were counted on

    def __post_init__(self):
        if self.calculation_end < self.calculation_start:
            raise InvalidSwapScheduleError(f"Period {self.index} ends before it starts")
        if (self.pricing_start is None) != (self.pricing_end is None):
            raise InvalidSwapScheduleError("A pricing window states both its start and its end")
        if self.pricing_start is not None and self.pricing_end < self.pricing_start:
            raise InvalidSwapScheduleError(f"Period {self.index}'s pricing window ends before it starts")
        object.__setattr__(self, "fixing_dates", tuple(sorted(self.fixing_dates)))
        if self.fixing_dates and self.pricing_start is None:
            raise InvalidSwapScheduleError("Fixing dates belong to a pricing window")
        if self.fixing_dates and not (self.pricing_start <= self.fixing_dates[0]
                                      and self.fixing_dates[-1] <= self.pricing_end):
            raise InvalidSwapScheduleError(f"Period {self.index} has a fixing date outside its pricing window")
        if self.pricing_end is not None and self.determination_date < self.pricing_end:
            raise InvalidSwapScheduleError("A period cannot be determined before its pricing window ends")
        if self.notice_date is not None and self.notice_date > self.payment_date:
            raise InvalidSwapScheduleError(f"Period {self.index}'s notice falls after its payment date")
        if self.stub_position not in (None, "front", "back"):
            raise InvalidSwapScheduleError("stub_position is 'front', 'back' or None")
        if self.stub_position is not None and not self.is_stub:
            raise InvalidSwapScheduleError("Only a stub has a stub position")

    @property
    def calculation_days(self) -> int:
        return (self.calculation_end - self.calculation_start).days + 1

    @property
    def priced(self) -> bool:
        return self.pricing_start is not None
