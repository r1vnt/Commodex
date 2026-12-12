"""Optional adapter for pandas-market-calendars (sessions, special opens, interruptions, breaks)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from importlib import import_module
from typing import Any

from ..business_days import BusinessDayCalendar
from ..enums import CalendarStatus, VerificationStatus
from ..exceptions import BackendDataError, BackendUnavailableError
from ..types import CalendarProvenance, TimeInterval
from ._backend_validation import (
    backend_timezone,
    date_label,
    imported_business_calendar,
    utc_instant,
    validate_declared_coverage,
    validate_name,
    validate_range,
    validate_session_label,
)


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


def import_pmc_calendar(
    calendar_name: str,
    start_date: date,
    end_date: date,
    *,
    backend: Any = None,
) -> PMCImportedSchedule:
    """Adapt a pandas-market-calendars schedule into a :class:`BusinessDayCalendar` and session list."""
    validate_range(start_date, end_date)
    validate_name(calendar_name)
    pmc = _load_pmc(backend)
    try:
        cal = pmc.get_calendar(calendar_name)
        zone = backend_timezone(cal)
        validate_declared_coverage(cal, start_date, end_date)
        last_inclusive = end_date - timedelta(days=1)
        sched = cal.schedule(
            start_date=start_date.isoformat(), end_date=last_inclusive.isoformat()
        )
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError(
            f"Failed loading pandas-market-calendars schedule {calendar_name!r}.",
            cause=exc,
        ) from exc

    open_dates: list[date] = []
    sessions: list[TimeInterval] = []
    breaks: list[TimeInterval] = []
    if not callable(getattr(sched, "iterrows", None)):
        raise BackendDataError("Backend schedule must provide structured session rows.")
    try:
        for idx, row in sched.iterrows():
            d = date_label(idx)
            if not start_date <= d < end_date or (open_dates and d <= open_dates[-1]):
                raise BackendDataError(
                    "Backend session labels must be unique, ordered, and inside requested coverage."
                )
            if "market_open" not in row or "market_close" not in row:
                raise BackendDataError(
                    "Each backend session requires an opening and closing timestamp."
                )
            interval = TimeInterval(
                utc_instant(row["market_open"]), utc_instant(row["market_close"])
            )
            if interval.is_empty():
                raise BackendDataError("Backend session must be nonempty.")
            validate_session_label(d, interval, zone)
            if sessions and interval.start < sessions[-1].end:
                raise BackendDataError(
                    "Backend sessions overlap or are not ordered in absolute time."
                )
            open_dates.append(d)
            sessions.append(interval)
            # Missing break columns or paired NaT values mean no break. A
            # one-sided break cannot safely be converted into an interval.
            bs = row.get("break_start")
            be = row.get("break_end")
            missing_start = bs is None or str(bs) == "NaT"
            missing_end = be is None or str(be) == "NaT"
            if missing_start != missing_end:
                raise BackendDataError("Backend breaks require both endpoints.")
            if not missing_start:
                pause = TimeInterval(utc_instant(bs), utc_instant(be))
                if (
                    pause.is_empty()
                    or pause.start < interval.start
                    or pause.end > interval.end
                ):
                    raise BackendDataError(
                        "Backend break must be a nonempty interval inside its own session."
                    )
                breaks.append(pause)
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError(
            "Invalid pandas-market-calendars session response.", cause=exc
        ) from exc
    bcal, holidays = imported_business_calendar(open_dates, start_date, end_date)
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
