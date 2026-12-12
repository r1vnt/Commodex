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
from ._backend_validation import (
    backend_timezone,
    imported_business_calendar,
    validate_declared_coverage,
    validate_name,
    validate_open_dates,
    validate_range,
)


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
    validate_range(start_date, end_date)
    validate_name(exchange_code)
    ec = _load_ec(backend)
    try:
        cal = ec.get_calendar(exchange_code)
        backend_timezone(cal)
        validate_declared_coverage(cal, start_date, end_date)
        sessions = cal.sessions_in_range(
            start_date.isoformat(), (end_date - timedelta(days=1)).isoformat()
        )
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError(
            f"Failed loading exchange_calendars {exchange_code!r}.", cause=exc
        ) from exc

    try:
        open_dates = validate_open_dates(sessions, start_date, end_date)
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError(
            "Invalid exchange-calendars session response.", cause=exc
        ) from exc
    bcal, closed = imported_business_calendar(open_dates, start_date, end_date)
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
