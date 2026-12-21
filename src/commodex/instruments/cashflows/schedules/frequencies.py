"""Cashflow schedule frequency definitions and Gregorian stepping via ``commodex.core.calendar``."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ....core.calendar import calendar_days as cd
from ....core.calendar.enums import EndOfMonthPolicy

__all__ = (
    "ScheduleFrequency",
    "FrequencySpec",
    "advance_by_frequency",
    "generate_unadjusted_dates",
)


class ScheduleFrequency(StrEnum):
    """Standard and irregular cashflow schedule frequencies."""

    DAILY = "daily"
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    MONTHLY = "monthly"
    BIMONTHLY = "bimonthly"
    QUARTERLY = "quarterly"
    SEMI_ANNUAL = "semi_annual"
    ANNUAL = "annual"
    ONCE = "once"
    IRREGULAR = "irregular"


@dataclass(frozen=True, slots=True, kw_only=True)
class FrequencySpec:
    """Declarative frequency specification supporting regular intervals, roll days, EOM, and irregular dates."""

    frequency: ScheduleFrequency
    step_count: int = 1
    roll_day: int | None = None
    end_of_month: bool = False
    explicit_dates: tuple[date, ...] = ()

    def __post_init__(self) -> None:
        freq = (
            self.frequency
            if isinstance(self.frequency, ScheduleFrequency)
            else ScheduleFrequency(str(self.frequency))
        )
        if isinstance(self.step_count, bool) or not isinstance(self.step_count, int) or self.step_count < 1:
            raise ValueError(f"step_count must be an int >= 1 (got {self.step_count!r})")
        if self.roll_day is not None:
            if isinstance(self.roll_day, bool) or not isinstance(self.roll_day, int) or not (1 <= self.roll_day <= 31):
                raise ValueError(f"roll_day must be in 1..31 (got {self.roll_day!r})")
        if not isinstance(self.end_of_month, bool):
            raise TypeError("end_of_month must be a bool")

        cleaned_dates = tuple(self.explicit_dates)
        for d in cleaned_dates:
            if type(d) is not date:
                raise TypeError("explicit_dates must contain datetime.date instances")
        if len(cleaned_dates) >= 2:
            for prev, curr in zip(cleaned_dates, cleaned_dates[1:]):
                if curr <= prev:
                    raise ValueError("explicit_dates must be strictly ascending")

        if freq is ScheduleFrequency.IRREGULAR and not cleaned_dates:
            raise ValueError("ScheduleFrequency.IRREGULAR requires non-empty explicit_dates")

        object.__setattr__(self, "frequency", freq)
        object.__setattr__(self, "explicit_dates", cleaned_dates)


def _apply_roll_day(day: date, spec: FrequencySpec) -> date:
    if spec.end_of_month:
        return cd.end_of_month(day)
    if spec.roll_day is not None:
        last = monthrange(day.year, day.month)[1]
        return date(day.year, day.month, min(spec.roll_day, last))
    return day


def advance_by_frequency(anchor: date, spec: FrequencySpec | ScheduleFrequency, steps: int = 1) -> date:
    """Shift ``anchor`` forward (``steps > 0``) or backward (``steps < 0``) by ``steps`` frequency intervals."""
    if type(anchor) is not date:
        raise TypeError(f"anchor must be a datetime.date (got {type(anchor).__name__})")
    if isinstance(steps, bool) or not isinstance(steps, int):
        raise TypeError(f"steps must be an int (got {steps!r})")
    fspec = spec if isinstance(spec, FrequencySpec) else FrequencySpec(frequency=spec)
    if steps == 0:
        return anchor

    freq = fspec.frequency
    n = steps * fspec.step_count
    eom_policy = EndOfMonthPolicy.PRESERVE if fspec.end_of_month else EndOfMonthPolicy.CLAMP

    if freq is ScheduleFrequency.DAILY:
        return cd.add_days(anchor, n)
    if freq is ScheduleFrequency.WEEKLY:
        return cd.add_weeks(anchor, n)
    if freq is ScheduleFrequency.BIWEEKLY:
        return cd.add_weeks(anchor, 2 * n)
    if freq is ScheduleFrequency.MONTHLY:
        shifted = cd.add_months(anchor, n, end_of_month=eom_policy)
        return _apply_roll_day(shifted, fspec)
    if freq is ScheduleFrequency.BIMONTHLY:
        shifted = cd.add_months(anchor, 2 * n, end_of_month=eom_policy)
        return _apply_roll_day(shifted, fspec)
    if freq is ScheduleFrequency.QUARTERLY:
        shifted = cd.add_quarters(anchor, n, end_of_month=eom_policy)
        return _apply_roll_day(shifted, fspec)
    if freq is ScheduleFrequency.SEMI_ANNUAL:
        shifted = cd.add_months(anchor, 6 * n, end_of_month=eom_policy)
        return _apply_roll_day(shifted, fspec)
    if freq is ScheduleFrequency.ANNUAL:
        shifted = cd.add_years(anchor, n, end_of_month=eom_policy)
        return _apply_roll_day(shifted, fspec)
    raise ValueError(f"Cannot step incrementally with frequency={freq.value!r}")


def generate_unadjusted_dates(
    start_date: date,
    end_date: date,
    spec: FrequencySpec | ScheduleFrequency,
    *,
    backward: bool = False,
) -> tuple[date, ...]:
    """Generate sorted unadjusted boundary dates spanning ``[start_date, end_date]``."""
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be datetime.date instances")
    if end_date <= start_date:
        raise ValueError(f"end_date ({end_date}) must be strictly after start_date ({start_date})")

    fspec = spec if isinstance(spec, FrequencySpec) else FrequencySpec(frequency=spec)
    if fspec.frequency is ScheduleFrequency.ONCE:
        return (start_date, end_date)
    if fspec.frequency is ScheduleFrequency.IRREGULAR:
        interior = [d for d in fspec.explicit_dates if start_date < d < end_date]
        return (start_date, *interior, end_date)

    dates: list[date] = []
    if backward:
        k = 0
        while True:
            cur = advance_by_frequency(end_date, fspec, -k)
            if cur <= start_date:
                break
            dates.append(cur)
            k += 1
        dates.append(start_date)
        dates.reverse()
        return tuple(dates)

    k = 0
    while True:
        cur = advance_by_frequency(start_date, fspec, k)
        if cur >= end_date:
            break
        dates.append(cur)
        k += 1
    dates.append(end_date)
    return tuple(dates)
