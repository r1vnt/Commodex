"""Dependency-free validation shared by optional external calendar imports."""

from collections.abc import Iterable  # noqa: F401  (kept in case callers import it from here)
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from itertools import islice
from operator import lt
from zoneinfo import ZoneInfo

from ..business_days import BusinessDayCalendar
from ..exceptions import BackendDataError
from ..types import UTCTimestamp

_MAX_DAYS = 36600
_MSG_TYPE = "Adapter coverage bounds must be date objects (not datetime)."
_MSG_RANGE = f"Adapter coverage must be a nonempty half-open date range of at most {_MAX_DAYS} days."

def validate_range(start, end):
    #Checks that a pair of dates forms a valid coverage window and raises "BackendDataError if it doesn't, returning nothing on success."
    if type(start) is not date or type(end) is not date: #Both start and end must be exactly datetime.date objects. Strings, ints, None, and datetime objects (even though datetime is a subclass of date) are rejected.
        raise BackendDataError(_MSG_TYPE)
    n = end.toordinal() - start.toordinal() #The number of days from start to end must be at least 1 and at most 36,600 (roughly 100 years).
    if not 0 < n <= _MAX_DAYS:
        raise BackendDataError(_MSG_RANGE)

_MSG_NAME = "Backend calendar identity must be nonempty text."

def validate_name(name):
    """validate_name checks that a calendar name is a real, non-blank string, and raises BackendDataError if not. It returns nothing on success."""
    if type(name) is not str or not name or name.isspace():
        #type(name) is not str requires an exact str. None, ints, bytes, and str subclasses are rejected (subclasses fail because type(x) is str is stricter than isinstance)
        #"not name" rejects the empty string and name.isspace() rejects whitespace-only text, so "", "   ", and "\n\t" are all rejected. This avoids the allocation that name.strip() would make.
        raise BackendDataError(_MSG_NAME)

_ZERO = timedelta(0)
_MSG_MIDNIGHT = "Backend session labels must be midnight dates."
_MSG_TZ = "Backend session labels must be timezone-naive or UTC midnight dates."
_MSG_INVALID = "Backend returned an invalid session date label."

def date_label(value):
    """
    Normalize a backend "session label" into a plain datetime.date, or raise
    BackendDataError if it isn't a clean calendar date.

    Accepts, in order:
    - An exact date, returned unchanged (a datetime fails the exact-type check and moves on).
    - A 10-character YYYY-MM-DD string, parsed with date.fromisoformat.
    - A datetime (including a pandas Timestamp, or anything with to_pydatetime())
      that is exactly midnight and either naive or UTC. Returns .date().
    - Anything else raises "invalid session date label".
    """
    t = type(value)  # Look up the type once and reuse it in the checks below.
    if t is date:  # Fast path: already an exact date, return as is.
        return value

    if t is str:  # String branch: only exact str objects get in.
        # Length 10 matches YYYY-MM-DD. The two dash checks reject the other
        # 10-character form Python 3.11+ accepts (week dates like "2024-W01-1"),
        # which replaces the old isoformat() round trip and avoids a string allocation.
        if len(value) == 10 and value[4] == "-" and value[7] == "-":
            try:
                return date.fromisoformat(value)  # Valid date, return directly.
            except ValueError:
                pass  # Not a real date (e.g. "2024-13-45"), fall through to the error.
        raise BackendDataError(_MSG_INVALID)

    if not isinstance(value, datetime):
        # Not a datetime yet. Try objects that can convert to one.
        # A pandas Timestamp is already a datetime subclass, so it skips this block.
        convert = getattr(value, "to_pydatetime", None)
        if convert is None:  # No converter, so it's an unsupported type (int, None, list...).
            raise BackendDataError(_MSG_INVALID)
        value = convert()
        if not isinstance(value, datetime):  # Converter returned something unexpected.
            raise BackendDataError(_MSG_INVALID)

    # From here on, value is a datetime (or subclass).
    if value.hour or value.minute or value.second or value.microsecond:
        # Any nonzero time component means it isn't midnight. Avoids building a time object.
        raise BackendDataError(_MSG_MIDNIGHT)
    offset = value.utcoffset()  # One call: None for naive values, a timedelta for aware ones.
    if offset is not None and offset != _ZERO:
        # Timezone-aware values must be at UTC offset zero. Naive values skip this check.
        raise BackendDataError(_MSG_TZ)
    return value.date()  # All checks passed, return the date part.

_MSG_BAD_ZONE = "Backend calendar timezone must be a valid named IANA timezone."

@lru_cache(maxsize=512)  # ~600 valid IANA names exist, so this can't grow unbounded.
def _zone(key):
    # Cached lookup: a repeat of a valid key is just a dict hit.
    # lru_cache doesn't cache exceptions, so bad keys are re-checked each time.
    try:
        return ZoneInfo(key)
    except (ValueError, KeyError, OSError) as exc:
        # ValueError: malformed key (e.g. "../etc")
        # KeyError: unknown name (ZoneInfoNotFoundError subclasses it)
        # OSError: key points at a directory or unreadable file (e.g. "America")
        raise BackendDataError(_MSG_BAD_ZONE, cause=exc) from exc

def backend_timezone(calendar):
    declared = getattr(calendar, "tz", None)  # None if the calendar has no tz attribute.
    if declared is None:  # No timezone declared, so return None.
        return None
    # Skip str() when it's already a plain string (the common case). Objects like
    # ZoneInfo or pytz zones get converted to their name. The key is always a
    # str here, so it is always hashable for the cache.
    return _zone(declared if type(declared) is str else str(declared))

_MSG_BEFORE_FIRST = "Requested coverage starts before the backend's first supported session."
_MSG_AFTER_LAST = "Requested coverage ends after the backend's last supported session."

def validate_declared_coverage(calendar, start, end):
    """
    Check that the half-open window [start, end) fits inside the sessions the
    calendar declares it supports. Returns nothing on success, raises
    BackendDataError otherwise. Either bound may be absent, in which case that
    side is not checked.

    Assumes start and end are exact dates (call validate_range first).
    """
    # Read the declared first session, or None if the calendar doesn't expose one.
    first = getattr(calendar, "first_session", None)
    if first is not None and start < date_label(first):
        # date_label normalizes the backend value (date, midnight datetime,
        # Timestamp, ISO string) to a plain date so the comparison is valid.
        # The window starts before the earliest supported session.
        raise BackendDataError(_MSG_BEFORE_FIRST)

    # Looked up after the first check, so it's skipped if that check already raised.
    last = getattr(calendar, "last_session", None)
    if last is not None and end.toordinal() - 1 > date_label(last).toordinal():
        # end is exclusive, so the final requested day is end - 1. Comparing
        # ordinals (plain ints) avoids allocating a timedelta and a new date.
        # The window ends after the latest supported session.
        raise BackendDataError(_MSG_AFTER_LAST)

_MSG_NOT_ITERABLE = "Backend sessions must be an iterable of date labels."
_MSG_OUTSIDE = "Backend returned a session date outside requested coverage."
_MSG_ORDER = "Backend session dates must be unique and strictly increasing."
_MSG_TOO_MANY = "Backend returned more sessions than requested date labels."

def validate_open_dates(values, start, end):
    """
    Validate the backend's session dates against the half-open window
    [start, end) and return them as a tuple of plain dates.

    Assumes start and end are exact dates (call validate_range first).
    """
    # Strings and bytes are iterable but never a valid list of date labels.
    if isinstance(values, (str, bytes)):
        raise BackendDataError(_MSG_NOT_ITERABLE)
    try:
        it = iter(values)  # Cheaper than an isinstance check against an ABC.
    except TypeError:
        raise BackendDataError(_MSG_NOT_ITERABLE) from None

    # Maximum number of sessions the window can hold, computed once, with ints.
    limit = end.toordinal() - start.toordinal()

    # Normalise every label in one comprehension. Exact dates skip the
    # date_label call entirely. islice caps consumption at limit + 1 items,
    # so a huge or endless iterator can't exhaust memory.
    days = [d if type(d) is date else date_label(d) for d in islice(it, limit + 1)]

    # More items than days in the window means the backend over-delivered.
    if len(days) > limit:
        raise BackendDataError(_MSG_TOO_MANY)

    if not days:  # Empty is valid: no sessions in the window.
        return ()

    # Strictly increasing check, run at C speed: compares each item with the
    # next using operator.lt, with no Python-level loop.
    if not all(map(lt, days, islice(days, 1, None))):
        raise BackendDataError(_MSG_ORDER)

    # Because the list is strictly increasing, only the first and last items
    # need a range check. Everything in between is guaranteed to be inside.
    if days[0] < start or days[-1] >= end:
        raise BackendDataError(_MSG_OUTSIDE)

    return tuple(days)

def imported_business_calendar(open_dates, start, end):
    """
    Preserve explicit weekend openings instead of assuming every venue is Mon-Fri.

    Returns (BusinessDayCalendar, tuple_of_closed_weekdays). Assumes open_dates
    are exact dates inside [start, end), as returned by validate_open_dates.
    """
    # Work in ordinals (plain ints) so the loop allocates no dates or timedeltas.
    start_ord = start.toordinal()
    end_ord = end.toordinal()
    open_ords = {d.toordinal() for d in open_dates}  # Int lookups are cheaper than date hashing. Built straight from open_dates, so no intermediate frozenset of dates.

    # date.fromordinal(1) is a Monday, so o % 7 is 1..5 for Mon-Fri, 6 for Sat, 0 for Sun.
    # Only closed weekdays survive the filter, and only those get turned into dates.
    closed = tuple(map(date.fromordinal, [o for o in range(start_ord, end_ord) if 1 <= o % 7 <= 5 and o not in open_ords],))  # Already in ascending order because range is ascending.

    # Weekend dates the backend explicitly reports as open: the same modulo test,
    # inverted, with no weekday() method call per date.
    working_days = frozenset(map(date.fromordinal, [o for o in open_ords if not 1 <= o % 7 <= 5]))

    return (
        BusinessDayCalendar(
            holidays=frozenset(closed),
            working_days=working_days,
            valid_from=start,
            valid_to=date.fromordinal(end_ord - 1),  # Last included day, no timedelta needed.
        ),
        closed,
    )

_MSG_INSTANT = "Backend session timestamps must be valid timezone-aware datetimes."

def utc_instant(value):
    """
    Normalize a backend timestamp into a UTCTimestamp, or raise BackendDataError
    if it isn't a valid timezone-aware datetime.
    """
    t = type(value)  # Look up the type once and reuse it.
    if t is datetime:  # Most likely input, so checked first. Skips hasattr entirely.
        pass
    elif isinstance(value, UTCTimestamp):  # isinstance (not exact type) so UTCTimestamp subclasses are still accepted. Only reached when the input isn't a plain datetime.
        return value
    elif hasattr(value, "to_pydatetime"):  # Timestamp or similar: convert to datetime.
        value = value.to_pydatetime()
        if type(value) is not datetime:  # Converter returned something unexpected.
            raise BackendDataError(_MSG_INSTANT)
    else:  # Unsupported type (str, int, None, list...).
        raise BackendDataError(_MSG_INSTANT)

    # utcoffset() returns None for naive values, and also for aware values whose
    # tzinfo declines to give an offset. One call covers both cases, so the
    # separate tzinfo-is-None check is unnecessary.
    if value.utcoffset() is None:
        raise BackendDataError(_MSG_INSTANT)
    return UTCTimestamp(value)

_MIDNIGHT = time()  # Built once instead of on every call.
_ONE_DAY = timedelta(days=1)
_MSG_TRADE_DATE = ("Backend session does not intersect its local session date; unsupported trade-date attribution.")

def validate_session_label(day, interval, zone):
    """
    Daily schedule imports support sessions intersecting their local date label.

    Overnight starts are retained. More unusual trade-date attribution needs a
    dedicated explicit adapter instead of guessing from backend timestamps.
    """
    zone = zone or UTC  # Default to UTC when the calendar declares no timezone.

    # Local midnight at the start of the labelled day.
    local_start = datetime.combine(day, _MIDNIGHT, zone)

    # Adding a timedelta to an aware datetime is wall-clock arithmetic, so this
    # is the next local midnight (same as combining day + 1 with midnight), with
    # no extra date addition or second combine call.
    local_end = local_start + _ONE_DAY

    # Half-open overlap test: the interval misses the day if it ends at or
    # before the day starts, or starts at or after the day ends.
    if interval.end.value <= local_start or interval.start.value >= local_end:
        raise BackendDataError(_MSG_TRADE_DATE)