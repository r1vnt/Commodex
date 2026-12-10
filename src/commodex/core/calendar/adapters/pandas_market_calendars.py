"""Optional adapter for pandas-market-calendars (sessions, special opens, interruptions, breaks)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from importlib import import_module
from typing import Any

from ..business_days import BusinessDayCalendar
from ..enums import CalendarStatus, VerificationStatus
from ..exceptions import BackendDataError, BackendUnavailableError
from ..types import CalendarProvenance, TimeInterval, UTCTimestamp


def _load_pmc(backend: Any = None) -> Any:
    if backend is not None:
        return backend
    try:
        return import_module("pandas_market_calendars")
    except ModuleNotFoundError as exc:
        raise BackendUnavailableError(
            "pandas-market-calendars is not installed; install commodex[calendars] to use this adapter.",
            cause=exc,
        ) from exc


@dataclass(frozen=True, slots=True)
class PMCImportedSchedule:
    """Imported schedule extracted from pandas-market-calendars for comparison or non-core calendars."""

    exchange_code: str
    start_date: date
    end_date: date
    open_dates: tuple[date, ...]
    closed_weekdays: tuple[date, ...]
    session_intervals: tuple[TimeInterval, ...]
    break_intervals: tuple[TimeInterval, ...]
    calendar: BusinessDayCalendar
    provenance: CalendarProvenance


def _to_date(val: Any) -> date:
    if type(val) is date:
        return val
    if hasattr(val, "date") and callable(val.date):
        return val.date()
    return date.fromisoformat(str(val)[:10])


def _to_utc(val: Any) -> UTCTimestamp:
    if isinstance(val, UTCTimestamp):
        return val
    if hasattr(val, "to_pydatetime"):
        val = val.to_pydatetime()
    return UTCTimestamp(val)


def import_pmc_calendar(
    calendar_name: str,
    start_date: date,
    end_date: date,
    *,
    backend: Any = None,
) -> PMCImportedSchedule:
    """Adapt a pandas-market-calendars schedule into a :class:`BusinessDayCalendar` and session list."""
    if type(start_date) is not date or type(end_date) is not date or end_date <= start_date:
        raise BackendDataError("start_date and end_date must form a nonempty half-open date range.")
    pmc = _load_pmc(backend)
    try:
        cal = pmc.get_calendar(calendar_name)
        last_inclusive = end_date - timedelta(days=1)
        sched = cal.schedule(start_date=start_date.isoformat(), end_date=last_inclusive.isoformat())
    except Exception as exc:
        raise BackendDataError(f"Failed loading pandas-market-calendars schedule {calendar_name!r}.", cause=exc) from exc

    open_dates: list[date] = []
    sessions: list[TimeInterval] = []
    breaks: list[TimeInterval] = []
    if hasattr(sched, "iterrows"):
        for idx, row in sched.iterrows():
            d = _to_date(idx)
            open_dates.append(d)
            if "market_open" in row and "market_close" in row:
                sessions.append(TimeInterval(_to_utc(row["market_open"]), _to_utc(row["market_close"])))
            if "break_start" in row and "break_end" in row and row["break_start"] is not None and row["break_end"] is not None:
                bs = row["break_start"]
                be = row["break_end"]
                if str(bs) != "NaT" and str(be) != "NaT":
                    breaks.append(TimeInterval(_to_utc(bs), _to_utc(be)))
    open_set = set(open_dates)
    holidays: list[date] = []
    cur = start_date
    while cur < end_date:
        if cur.weekday() < 5 and cur not in open_set:
            holidays.append(cur)
        cur += timedelta(days=1)

    bcal = BusinessDayCalendar(
        holidays=frozenset(holidays),
        valid_from=start_date,
        valid_to=end_date - timedelta(days=1),
    )
    prov = CalendarProvenance(
        source=f"pandas_market_calendars:{calendar_name}",
        status=CalendarStatus.CONFIRMED,
        verification_status=VerificationStatus.UNVERIFIED,
    )
    return PMCImportedSchedule(
        exchange_code=calendar_name,
        start_date=start_date,
        end_date=end_date,
        open_dates=tuple(open_dates),
        closed_weekdays=tuple(holidays),
        session_intervals=tuple(sessions),
        break_intervals=tuple(breaks),
        calendar=bcal,
        provenance=prov,
    )


__all__ = ("PMCImportedSchedule", "import_pmc_calendar")
