"""Optional adapter for exchange-calendars as an external comparison/import source."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from importlib import import_module
from typing import Any
from functools import lru_cache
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


_MSG_NO_EC = "exchange-calendars is not installed; install commodex[calendars] to use this adapter."

@lru_cache(maxsize=1)
def _default_ec():
    # Resolve the default module once. lru_cache doesn't cache exceptions, so if
    # the package is missing the next call retries (e.g. after it gets installed).
    return import_module("exchange_calendars")

def _load_ec(backend: Any = None) -> Any:
    if backend is not None:  # A supplied backend always wins, no import needed.
        return backend
    try:
        return _default_ec()  # Cached after the first successful import.
    except ModuleNotFoundError as exc:
        raise BackendUnavailableError(_MSG_NO_EC, cause=exc) from exc

@dataclass(frozen=True, slots=True)  # frozen: immutable result. slots: no per-instance __dict__, less memory, faster attribute access.
class ExchangeCalendarImportResult:
    exchange_code: str                    # Exchange identifier, e.g. "XNYS".
    start_date: date                      # First day of the requested window (inclusive).
    end_date: date                        # End of the requested window (exclusive, half-open).
    open_dates: tuple[date, ...]          # Sessions the exchange is open, ascending and unique.
    closed_weekdays: tuple[date, ...]     # Mon-Fri days in the window with no session, ascending.
    calendar: BusinessDayCalendar         # Calendar built from the open dates.
    provenance: CalendarProvenance        # Where this data came from and its confirmation status.

def _bulk_session_dates(sessions):
    """Convert a tz-naive pandas DatetimeIndex of midnights to a list of dates in one shot.

    Returns None whenever the input isn't clearly that shape, so the caller falls
    back to the per-item validation path (which also produces the error messages).
    """
    normalize = getattr(sessions, "normalize", None)  # Only pandas-like indexes have this.
    if normalize is None or getattr(sessions, "tz", None) is not None:
        return None  # Not a naive DatetimeIndex: use the slow, fully general path.
    try:
        # Every value must equal its own midnight. NaT never compares equal, so it
        # also falls back (and is then rejected by date_label).
        if not (sessions == normalize()).all():
            return None
        return sessions.date.tolist()  # One vectorised pass, returns exact datetime.date objects.
    except Exception:
        return None  # Anything unexpected: let the general path decide.


def import_exchange_calendar(exchange_code: str,start_date: date,end_date: date,*,backend: Any = None,) -> ExchangeCalendarImportResult:
    """Adapt an ``exchange_calendars`` calendar without making Commodex depend on it."""
    validate_range(start_date, end_date)  # Cheap int checks first, before any backend work.
    validate_name(exchange_code)
    ec = _load_ec(backend)
    try:
        cal = ec.get_calendar(exchange_code)
        backend_timezone(cal)  # Called only to validate: raises BackendDataError on a bad tz. The zone itself is cached by _zone.
        validate_declared_coverage(cal, start_date, end_date)
        # end_date is exclusive but sessions_in_range is inclusive, so ask for end - 1.
        # Ordinal arithmetic avoids allocating a timedelta.
        sessions = cal.sessions_in_range(start_date.isoformat(), date.fromordinal(end_date.toordinal() - 1).isoformat())
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError(f"Failed loading exchange_calendars {exchange_code!r}.", cause=exc) from exc

    try:
        # Fast path for a pandas index of midnights: one vectorised conversion, after
        # which validate_open_dates sees exact dates and skips date_label per item.
        bulk = _bulk_session_dates(sessions)
        open_dates = validate_open_dates(sessions if bulk is None else bulk, start_date, end_date)
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError("Invalid exchange-calendars session response.", cause=exc) from exc
    bcal, closed = imported_business_calendar(open_dates, start_date, end_date)
    prov = CalendarProvenance(source=f"exchange_calendars:{exchange_code}", status=CalendarStatus.CONFIRMED, verification_status=VerificationStatus.UNVERIFIED,)
    return ExchangeCalendarImportResult(
        exchange_code=exchange_code,
        start_date=start_date,
        end_date=end_date,
        open_dates=open_dates,
        closed_weekdays=closed,  # Already a tuple from imported_business_calendar, so no tuple() copy.
        calendar=bcal,
        provenance=prov,
    )

@lru_cache(maxsize=64)
def _cached_exchange_calendar(exchange_code, start_date, end_date):
    # Default backend only. lru_cache doesn't cache exceptions, so failures are retried.
    return import_exchange_calendar(exchange_code, start_date, end_date)

def cached_exchange_calendar(exchange_code: str, start_date: date, end_date: date) -> ExchangeCalendarImportResult:
    """Cached variant of import_exchange_calendar using the default backend.

    Safe to share because the result is a frozen dataclass of tuples and an
    immutable BusinessDayCalendar. Don't use it if the underlying calendar
    data can change while the process runs.
    """
    # Validate first so bad or unhashable inputs raise BackendDataError
    # instead of a TypeError from the cache.
    validate_range(start_date, end_date)
    validate_name(exchange_code)
    return _cached_exchange_calendar(exchange_code, start_date, end_date)

__all__ = ("ExchangeCalendarImportResult", "import_exchange_calendar")
