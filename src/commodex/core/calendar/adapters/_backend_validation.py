"""Dependency-free validation shared by optional external calendar imports."""

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ..business_days import BusinessDayCalendar
from ..exceptions import BackendDataError
from ..types import UTCTimestamp


def validate_range(start, end):
    if (
        type(start) is not date
        or type(end) is not date
        or not 0 < (end - start).days <= 36600
    ):
        raise BackendDataError(
            "Adapter coverage must be a nonempty half-open date range of at most 36600 days."
        )


def validate_name(name):
    if type(name) is not str or not name.strip():
        raise BackendDataError("Backend calendar identity must be nonempty text.")


def date_label(value):
    """Accept exact date labels or normalized midnight datetime labels only."""
    if type(value) is date:
        return value
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        if value.time().replace(tzinfo=None) != time():
            raise BackendDataError("Backend session labels must be midnight dates.")
        if value.tzinfo is not None and value.utcoffset() != timedelta():
            raise BackendDataError(
                "Backend session labels must be timezone-naive or UTC midnight dates."
            )
        result = value.date()
        if type(result) is date:
            return result
    if type(value) is str and len(value) == 10:
        try:
            result = date.fromisoformat(value)
            if result.isoformat() == value:
                return result
        except ValueError:
            pass
    raise BackendDataError("Backend returned an invalid session date label.")


def backend_timezone(calendar):
    declared = getattr(calendar, "tz", None)
    if declared is None:
        return None
    try:
        return ZoneInfo(str(declared))
    except (ValueError, KeyError, TypeError) as exc:
        raise BackendDataError(
            "Backend calendar timezone must be a valid named IANA timezone.", cause=exc
        ) from exc


def validate_declared_coverage(calendar, start, end):
    """Honor backend coverage declarations when the provider exposes them."""
    first = getattr(calendar, "first_session", None)
    last = getattr(calendar, "last_session", None)
    if first is not None and start < date_label(first):
        raise BackendDataError(
            "Requested coverage starts before the backend's first supported session."
        )
    if last is not None and end - timedelta(days=1) > date_label(last):
        raise BackendDataError(
            "Requested coverage ends after the backend's last supported session."
        )


def validate_open_dates(values, start, end):
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        raise BackendDataError("Backend sessions must be an iterable of date labels.")
    result = []
    for value in values:
        day = date_label(value)
        if not start <= day < end:
            raise BackendDataError(
                "Backend returned a session date outside requested coverage."
            )
        if result and day <= result[-1]:
            raise BackendDataError(
                "Backend session dates must be unique and strictly increasing."
            )
        result.append(day)
        if len(result) > (end - start).days:
            raise BackendDataError(
                "Backend returned more sessions than requested date labels."
            )
    return tuple(result)


def imported_business_calendar(open_dates, start, end):
    """Preserve explicit weekend openings instead of assuming every venue is Mon-Fri."""
    opens = frozenset(open_dates)
    closed = []
    for offset in range((end - start).days):
        day = start + timedelta(days=offset)
        if day.weekday() < 5 and day not in opens:
            closed.append(day)
    return (
        BusinessDayCalendar(
            holidays=frozenset(closed),
            working_days=frozenset(d for d in opens if d.weekday() >= 5),
            valid_from=start,
            valid_to=end - timedelta(days=1),
        ),
        tuple(closed),
    )


def utc_instant(value):
    if isinstance(value, UTCTimestamp):
        return value
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise BackendDataError(
            "Backend session timestamps must be valid timezone-aware datetimes."
        )
    return UTCTimestamp(value)


def validate_session_label(day, interval, zone):
    """Daily schedule imports support sessions intersecting their local date label.

    Overnight starts are retained. More unusual trade-date attribution needs a
    dedicated explicit adapter instead of guessing from backend timestamps.
    """
    zone = zone or UTC
    local_start = datetime.combine(day, time(), tzinfo=zone)
    local_end = datetime.combine(day + timedelta(days=1), time(), tzinfo=zone)
    if interval.end.value <= local_start or interval.start.value >= local_end:
        raise BackendDataError(
            "Backend session does not intersect its local session date; unsupported trade-date attribution."
        )
