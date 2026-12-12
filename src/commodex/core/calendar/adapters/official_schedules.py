"""Independent cross-checking utilities between Commodex calendars and external adapters."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ..business_days import is_business_day


@dataclass(frozen=True, slots=True)
class CalendarDiscrepancyReport:
    """Comparison summary identifying dates where Commodex and an external adapter disagree."""

    start_date: date
    end_date: date
    only_in_primary: tuple[date, ...]
    only_in_secondary: tuple[date, ...]
    matches: bool


def cross_check_calendars(
    primary_calendar: Any,
    secondary_calendar: Any,
    start_date: date,
    end_date: date,
) -> CalendarDiscrepancyReport:
    """Compare business-day eligibility between Commodex's calendar and an imported adapter calendar."""
    only_prim: list[date] = []
    only_sec: list[date] = []
    cur = start_date
    while cur < end_date:
        p_open = bool(is_business_day(cur, primary_calendar))
        s_open = bool(is_business_day(cur, secondary_calendar))
        if p_open and not s_open:
            only_prim.append(cur)
        elif s_open and not p_open:
            only_sec.append(cur)
        cur += timedelta(days=1)
    return CalendarDiscrepancyReport(
        start_date=start_date,
        end_date=end_date,
        only_in_primary=tuple(only_prim),
        only_in_secondary=tuple(only_sec),
        matches=not (only_prim or only_sec),
    )


__all__ = ("CalendarDiscrepancyReport", "cross_check_calendars")
