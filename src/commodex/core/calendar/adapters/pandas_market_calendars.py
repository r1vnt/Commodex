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
    """Lazily import pandas-market-calendars unless a custom/mock backend is injected."""
    if backend is not None:
        return backend
    try:
        return import_module("pandas_market_calendars")
    except ModuleNotFoundError as exc:
        raise BackendUnavailableError("pandas-market-calendars is not installed; install commodex[calendars] to use this adapter.", cause=exc,) from exc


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


def _is_missing_timestamp(val: Any) -> bool:
    """Fast null/NaT check without formatting timestamps into strings."""
    # pd.NaT, np.datetime64('NaT'), and float('nan') all evaluate True for `val != val`.
    return val is None or val != val


def _extract_sessions_columnar(sched: Any, start_date: date, end_date: date, zone: Any,) -> tuple[list[date], list[TimeInterval], list[TimeInterval]]:
    """Fast path: iterate over extracted columns instead of boxing a pd.Series per row."""
    # Preserve original iterrows() semantics for empty schedules that may omit columns.
    if len(sched) == 0:
        return [], [], []

    # Hoist schema validation out of the loop: DataFrame columns are invariant across rows.
    columns = sched.columns
    if "market_open" not in columns or "market_close" not in columns:
        raise BackendDataError("Each backend session requires an opening and closing timestamp.")

    # Convert index and required columns to plain Python lists once to eliminate
    # per-row pandas Series allocation and index-alignment overhead.
    idx_col = sched.index.tolist()
    open_col = sched["market_open"].tolist()
    close_col = sched["market_close"].tolist()

    has_bs = "break_start" in columns
    has_be = "break_end" in columns

    open_dates: list[date] = []
    sessions: list[TimeInterval] = []
    breaks: list[TimeInterval] = []

    # Bind frequently called helpers and list methods to locals (LOAD_FAST).
    _date_label = date_label
    _utc_instant = utc_instant
    _interval_cls = TimeInterval
    _validate_label = validate_session_label
    _append_date = open_dates.append
    _append_session = sessions.append

    # Track previous date and session end as scalars to avoid repeated list indexing.
    prev_date: date | None = None
    prev_end: Any = None

    if not has_bs and not has_be:
        # Dedicated fast loop when the exchange has no break columns at all.
        for idx, m_open, m_close in zip(idx_col, open_col, close_col):
            d = _date_label(idx)
            # Enforce half-open coverage [start_date, end_date) and strict monotonicity.
            if not start_date <= d < end_date or (prev_date is not None and d <= prev_date):
                raise BackendDataError("Backend session labels must be unique, ordered, and inside requested coverage.")
            interval = _interval_cls(_utc_instant(m_open), _utc_instant(m_close))
            if interval.is_empty():
                raise BackendDataError("Backend session must be nonempty.")
            # Verify the UTC session interval aligns with the local exchange date label.
            _validate_label(d, interval, zone)
            # Ensure consecutive sessions do not overlap in absolute UTC time.
            if prev_end is not None and interval.start < prev_end:
                raise BackendDataError("Backend sessions overlap or are not ordered in absolute time.")
            _append_date(d)
            _append_session(interval)
            prev_date = d
            prev_end = interval.end
    else:
        # Extract break columns once; pad with None if only one side is present
        # so the one-sided break check below catches malformed rows cleanly.
        n_rows = len(idx_col)
        bs_col = sched["break_start"].tolist() if has_bs else [None] * n_rows
        be_col = sched["break_end"].tolist() if has_be else [None] * n_rows
        _append_break = breaks.append
        _is_missing = _is_missing_timestamp

        for idx, m_open, m_close, bs, be in zip(idx_col, open_col, close_col, bs_col, be_col):
            d = _date_label(idx)
            if not start_date <= d < end_date or (prev_date is not None and d <= prev_date):
                raise BackendDataError("Backend session labels must be unique, ordered, and inside requested coverage.")
            interval = _interval_cls(_utc_instant(m_open), _utc_instant(m_close))
            if interval.is_empty():
                raise BackendDataError("Backend session must be nonempty.")
            _validate_label(d, interval, zone)
            if prev_end is not None and interval.start < prev_end:
                raise BackendDataError("Backend sessions overlap or are not ordered in absolute time.")
            _append_date(d)
            _append_session(interval)
            prev_date = d
            prev_end = interval.end

            # Missing break values or paired NaT values mean no break.
            # A one-sided break cannot safely be converted into an interval.
            missing_start = _is_missing(bs)
            missing_end = _is_missing(be)
            if missing_start != missing_end:
                raise BackendDataError("Backend breaks require both endpoints.")
            if not missing_start:
                pause = _interval_cls(_utc_instant(bs), _utc_instant(be))
                if (pause.is_empty() or pause.start < interval.start or pause.end > interval.end):
                    raise BackendDataError("Backend break must be a nonempty interval inside its own session.")
                _append_break(pause)

    return open_dates, sessions, breaks


def _extract_sessions_iterrows(sched: Any, start_date: date, end_date: date, zone: Any,) -> tuple[list[date], list[TimeInterval], list[TimeInterval]]:
    """Fallback for lightweight mock backends that only implement iterrows()."""
    open_dates: list[date] = []
    sessions: list[TimeInterval] = []
    breaks: list[TimeInterval] = []

    # Bind helpers to locals to reduce per-iteration lookup overhead even on the fallback path.
    _date_label = date_label
    _utc_instant = utc_instant
    _interval_cls = TimeInterval
    _validate_label = validate_session_label
    _is_missing = _is_missing_timestamp

    prev_date: date | None = None
    prev_end: Any = None

    for idx, row in sched.iterrows():
        d = _date_label(idx)
        if not start_date <= d < end_date or (prev_date is not None and d <= prev_date):
            raise BackendDataError("Backend session labels must be unique, ordered, and inside requested coverage.")
        if "market_open" not in row or "market_close" not in row:
            raise BackendDataError("Each backend session requires an opening and closing timestamp.")
        interval = _interval_cls(_utc_instant(row["market_open"]), _utc_instant(row["market_close"]))
        if interval.is_empty():
            raise BackendDataError("Backend session must be nonempty.")
        _validate_label(d, interval, zone)
        if prev_end is not None and interval.start < prev_end:
            raise BackendDataError("Backend sessions overlap or are not ordered in absolute time.")
        open_dates.append(d)
        sessions.append(interval)
        prev_date = d
        prev_end = interval.end

        # Validate optional intraday break endpoints.
        bs = row.get("break_start")
        be = row.get("break_end")
        missing_start = _is_missing(bs)
        missing_end = _is_missing(be)
        if missing_start != missing_end:
            raise BackendDataError("Backend breaks require both endpoints.")
        if not missing_start:
            pause = _interval_cls(_utc_instant(bs), _utc_instant(be))
            if (pause.is_empty() or pause.start < interval.start or pause.end > interval.end):
                raise BackendDataError("Backend break must be a nonempty interval inside its own session.")
            breaks.append(pause)

    return open_dates, sessions, breaks


def import_pmc_calendar(calendar_name: str, start_date: date, end_date: date, *,backend: Any = None,) -> PMCImportedSchedule:
    """Adapt a pandas-market-calendars schedule into a :class:`BusinessDayCalendar` and session list."""
    # Validate inputs before importing or querying the external backend.
    validate_range(start_date, end_date)
    validate_name(calendar_name)
    pmc = _load_pmc(backend)

    try:
        cal = pmc.get_calendar(calendar_name)
        zone = backend_timezone(cal)
        validate_declared_coverage(cal, start_date, end_date)
        # Commodex uses half-open [start_date, end_date); PMC's schedule() is inclusive on both ends.
        last_inclusive = end_date - timedelta(days=1)
        sched = cal.schedule(start_date=start_date.isoformat(), end_date=last_inclusive.isoformat())
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError(f"Failed loading pandas-market-calendars schedule {calendar_name!r}.", cause=exc,) from exc

    if not callable(getattr(sched, "iterrows", None)):
        raise BackendDataError("Backend schedule must provide structured session rows.")

    try:
        # Prefer the columnar fast path for real DataFrames; fall back for minimal test stubs.
        if hasattr(sched, "columns") and hasattr(sched, "index"):
            open_dates, sessions, breaks = _extract_sessions_columnar(sched, start_date, end_date, zone)
        else:
            open_dates, sessions, breaks = _extract_sessions_iterrows(sched, start_date, end_date, zone)
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError("Invalid pandas-market-calendars session response.", cause=exc) from exc

    # Derive the Commodex BusinessDayCalendar and closed-weekday holiday set from open_dates.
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