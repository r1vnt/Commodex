"""Optional adapter for exchange-calendars as an external comparison/import source."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from importlib import import_module
from typing import Any

from ..business_days import BusinessDayCalendar
from ..enums import CalendarStatus, VerificationStatus
from ..exceptions import BackendDataError, BackendUnavailableError
from ..types import CalendarProvenance


def _load_ec(backend: Any = None) -> Any:
    if backend is not None:
        return backend
    try:
        return import_module("exchange_calendars")
    except ModuleNotFoundError as exc:
        raise BackendUnavailableError(
            "exchange-calendars is not installed; install commodex[calendars] to use this adapter.",
            cause=exc,
        ) from exc


@dataclass(frozen=True, slots=True)
class ExchangeCalendarImportResult:
    exchange_code: str
    start_date: date
    end_date: date
    open_dates: tuple[date, ...]
    closed_weekdays: tuple[date, ...]
    calendar: BusinessDayCalendar
    provenance: CalendarProvenance


def import_exchange_calendar(
    exchange_code: str,
    start_date: date,
    end_date: date,
    *,
    backend: Any = None,
) -> ExchangeCalendarImportResult:
    """Adapt an ``exchange_calendars`` calendar without making Commodex depend on it."""
    if type(start_date) is not date or type(end_date) is not date or end_date <= start_date:
        raise BackendDataError("start_date and end_date must form a nonempty half-open date range.")
    ec = _load_ec(backend)
    try:
        cal = ec.get_calendar(exchange_code)
        sessions = cal.sessions_in_range(start_date.isoformat(), (end_date - timedelta(days=1)).isoformat())
    except Exception as exc:
        raise BackendDataError(f"Failed loading exchange_calendars {exchange_code!r}.", cause=exc) from exc

    open_dates = tuple(s.date() if hasattr(s, "date") else date.fromisoformat(str(s)[:10]) for s in sessions)
    open_set = set(open_dates)
    closed: list[date] = []
    cur = start_date
    while cur < end_date:
        if cur.weekday() < 5 and cur not in open_set:
            closed.append(cur)
        cur += timedelta(days=1)

    bcal = BusinessDayCalendar(holidays=frozenset(closed), valid_from=start_date, valid_to=end_date - timedelta(days=1))
    prov = CalendarProvenance(
        source=f"exchange_calendars:{exchange_code}",
        status=CalendarStatus.CONFIRMED,
        verification_status=VerificationStatus.UNVERIFIED,
    )
    return ExchangeCalendarImportResult(
        exchange_code=exchange_code,
        start_date=start_date,
        end_date=end_date,
        open_dates=open_dates,
        closed_weekdays=tuple(closed),
        calendar=bcal,
        provenance=prov,
    )


__all__ = ("ExchangeCalendarImportResult", "import_exchange_calendar")
