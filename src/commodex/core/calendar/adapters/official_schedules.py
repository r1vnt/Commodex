"""Independent cross-checking utilities between Commodex calendars and external adapters."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from ..business_days import is_business_day

# Optional NumPy dependency: used for Tier 2 vectorised checks when weekmasks differ.
try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]

# 7-element boolean tuple ordered Monday (index 0) through Sunday (index 6).
# True indicates a standard working day; False indicates a weekend day.
Weekmask = tuple[bool, bool, bool, bool, bool, bool, bool]
_STANDARD_WEEKMASK: Weekmask = (True, True, True, True, True, False, False)


@dataclass(frozen=True, slots=True)
class CalendarDiscrepancyReport:
    """Comparison summary identifying dates where Commodex and an external adapter disagree."""

    start_date: date
    end_date: date
    only_in_primary: tuple[date, ...]
    only_in_secondary: tuple[date, ...]
    matches: bool


def _extract_weekmask(calendar: Any) -> Weekmask | None:
    """Return a 7-bool Mon-Sun open-day mask if exposed by the calendar, else None."""
    # Bail out to the day-by-day fallback if the calendar supports working weekends
    # (e.g., Chinese make-up workdays), as a static weekmask cannot represent them.
    if getattr(calendar, "has_weekend_overrides", False) or getattr(calendar, "special_open_days", None):
        return None
    # Support NumPy-style binary string masks (e.g., "1111100") or 7-element sequences.
    mask = getattr(calendar, "weekmask", None)
    if isinstance(mask, str) and len(mask) == 7 and set(mask) <= {"0", "1"}:
        return tuple(c == "1" for c in mask)  # type: ignore[return-value]
    if isinstance(mask, (tuple, list)) and len(mask) == 7:
        return tuple(bool(x) for x in mask)  # type: ignore[return-value]
    # Support calendars that expose weekend weekday integers (e.g., {5, 6} for Sat/Sun).
    weekend_days = getattr(calendar, "weekend_days", None)
    if isinstance(weekend_days, (set, frozenset, tuple, list)):
        return tuple(day not in weekend_days for day in range(7))  # type: ignore[return-value]
    # If the calendar exposes holidays without a custom weekend rule, assume Mon-Fri.
    if hasattr(calendar, "holidays"):
        return _STANDARD_WEEKMASK
    return None


def _extract_holidays(calendar: Any, start_date: date, end_date: date,) -> set[date] | None:
    """Return holiday dates in [start_date, end_date), or None if unsupported."""
    holidays_attr = getattr(calendar, "holidays", None)
    if holidays_attr is None:
        return None
    # Handle both method-based APIs (e.g., cal.holidays(start, end)) and static iterables.
    raw: Iterable[date] = (holidays_attr(start_date, end_date) if callable(holidays_attr) else holidays_attr)
    # Enforce the half-open interval [start_date, end_date) to match the loop semantics.
    return {d for d in raw if start_date <= d < end_date}


def _cross_check_via_holiday_sets(p_holidays: set[date], s_holidays: set[date], weekmask: Weekmask, start_date: date, end_date: date,) -> CalendarDiscrepancyReport:
    """Tier 1 (O(H log H)): Set difference when both calendars share a weekmask."""
    # Discard holidays falling on weekends: both calendars are already closed on those days,
    # so a weekend holiday listed in only one calendar is not a business-day discrepancy.
    p_effective = {d for d in p_holidays if weekmask[d.weekday()]}
    s_effective = {d for d in s_holidays if weekmask[d.weekday()]}
    # Set-subtraction inversion:
    # - Open in primary & closed in secondary  <=>  holiday only in secondary.
    # - Open in secondary & closed in primary  <=>  holiday only in primary.
    only_prim = tuple(sorted(s_effective - p_effective))
    only_sec = tuple(sorted(p_effective - s_effective))
    return CalendarDiscrepancyReport(start_date=start_date, end_date=end_date, only_in_primary=only_prim, only_in_secondary=only_sec, matches=not (only_prim or only_sec),)


def _cross_check_via_numpy(p_holidays: set[date], s_holidays: set[date], p_mask: Weekmask, s_mask: Weekmask, start_date: date, end_date: date,) -> CalendarDiscrepancyReport:
    """Tier 2 (O(D) in C): Vectorised comparison when weekmasks differ."""
    # Build the full date range and holiday arrays in day-resolution datetime64.
    dates = np.arange(start_date, end_date, dtype="datetime64[D]")
    p_hol_arr = np.array(list(p_holidays), dtype="datetime64[D]")
    s_hol_arr = np.array(list(s_holidays), dtype="datetime64[D]")
    # Evaluate business-day masks in compiled C across the entire range.
    p_open = np.is_busday(dates, weekmask=p_mask, holidays=p_hol_arr)
    s_open = np.is_busday(dates, weekmask=s_mask, holidays=s_hol_arr)
    # Extract discrepancies via boolean indexing and convert back to stdlib date objects.
    only_prim = tuple(dates[p_open & ~s_open].tolist())
    only_sec = tuple(dates[s_open & ~p_open].tolist())
    return CalendarDiscrepancyReport(start_date=start_date, end_date=end_date, only_in_primary=only_prim, only_in_secondary=only_sec, matches=not (only_prim or only_sec),)


def _cross_check_day_by_day(primary_calendar: Any, secondary_calendar: Any, start_date: date, end_date: date, shared_weekmask: Weekmask | None = None,) -> CalendarDiscrepancyReport:
    """Tier 3 (O(D) in Python): Optimised fallback for black-box calendars."""
    only_prim: list[date] = []
    only_sec: list[date] = []

    # Bind globals and methods to local variables (LOAD_FAST) to cut per-iteration overhead.
    _is_bday = is_business_day
    _bool = bool
    _prim_append = only_prim.append
    _sec_append = only_sec.append
    _fromordinal = date.fromordinal

    start_ord = start_date.toordinal()
    end_ord = end_date.toordinal()

    if shared_weekmask is not None:
        # Proleptic Gregorian ordinal 1 (0001-01-01) is a Monday (weekday 0),
        # so (ordinal - 1) % 7 gives the exact weekday without allocating a date object.
        # Skipping shared weekend days avoids ~28.5% of all is_business_day calls.
        for ordinal in range(start_ord, end_ord):
            if not shared_weekmask[(ordinal - 1) % 7]:
                continue
            cur = _fromordinal(ordinal)
            p_open = _bool(_is_bday(cur, primary_calendar))
            s_open = _bool(_is_bday(cur, secondary_calendar))
            # Short-circuit on equality: ~99% of dates match, avoiding the inner branch.
            if p_open != s_open:
                if p_open:
                    _prim_append(cur)
                else:
                    _sec_append(cur)
    else:
        # Full scan when weekmasks are unknown or differ without NumPy available.
        for ordinal in range(start_ord, end_ord):
            cur = _fromordinal(ordinal)
            p_open = _bool(_is_bday(cur, primary_calendar))
            s_open = _bool(_is_bday(cur, secondary_calendar))
            if p_open != s_open:
                if p_open:
                    _prim_append(cur)
                else:
                    _sec_append(cur)

    return CalendarDiscrepancyReport(start_date=start_date, end_date=end_date, only_in_primary=tuple(only_prim), only_in_secondary=tuple(only_sec),matches=not (only_prim or only_sec),)


def cross_check_calendars(primary_calendar: Any, secondary_calendar: Any, start_date: date,end_date: date,) -> CalendarDiscrepancyReport:
    """Compare business-day eligibility between Commodex's calendar and an imported adapter calendar."""
    # Guard against empty or inverted date ranges before doing any calendar introspection.
    if start_date >= end_date:
        return CalendarDiscrepancyReport(start_date=start_date, end_date=end_date, only_in_primary=(), only_in_secondary=(), matches=True,)

    # Attempt to introspect both calendars to select the fastest valid execution tier.
    p_mask = _extract_weekmask(primary_calendar)
    s_mask = _extract_weekmask(secondary_calendar)
    p_holidays = _extract_holidays(primary_calendar, start_date, end_date)
    s_holidays = _extract_holidays(secondary_calendar, start_date, end_date)

    if p_holidays is not None and s_holidays is not None and p_mask is not None and s_mask is not None:
        # Tier 1: Identical weekmasks -> pure holiday set difference.
        if p_mask == s_mask:
            return _cross_check_via_holiday_sets(p_holidays, s_holidays, p_mask, start_date, end_date)
        # Tier 2: Different weekmasks (e.g., Mon-Fri vs Sun-Thu) -> NumPy vectorisation.
        if np is not None:
            return _cross_check_via_numpy(p_holidays, s_holidays, p_mask, s_mask, start_date, end_date)

    # Tier 3: Fallback to the optimised day-by-day loop, still skipping shared weekends if known.
    shared_mask = p_mask if (p_mask is not None and p_mask == s_mask) else None
    return _cross_check_day_by_day(primary_calendar, secondary_calendar, start_date, end_date, shared_weekmask=shared_mask,)


__all__ = ("CalendarDiscrepancyReport", "cross_check_calendars")
