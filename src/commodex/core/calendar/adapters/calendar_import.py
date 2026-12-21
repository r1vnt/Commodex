"""Optional holiday and Pydantic schema import adapters."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from importlib import import_module
from typing import Any

from ..business_days import BusinessDayCalendar
from ..enums import CalendarStatus, CalendarType
from ..exceptions import (
    BackendDataError,
    BackendUnavailableError,
    InvalidCalendarPayloadError,
)
from ..types import CalendarDefinition, CalendarProvenance, HolidayRule, WeekMask

_WEEKDAYS = range(7)
_DATE_ONLY = {date}  # Allowed key types; compared against the set of observed types.
_MSG_ID = "Country and optional subdivision must be nonempty identifiers."
_MSG_YEARS = "Supply explicit valid holiday years."
_MSG_CONTIG = "Holiday years must be unique and contiguous; gaps cannot be represented as covered dates."
_MSG_MAPPING = "Holiday backend must return a date-to-name mapping."
_MSG_DATE = "Holiday backend returned a malformed date."
_MSG_COVER = "Holiday backend did not cover all requested years."
_MSG_WEEK = "Holiday backend returned unsupported working-week metadata."
_MSG_EXC = "Holiday backend returned malformed exceptional working dates."
_MSG_NO_HOLIDAYS = "holidays package is not installed; install commodex[calendars] to use this adapter."


@lru_cache(maxsize=1)
def _default_backend():
    """Resolve the default holidays backend once.

    lru_cache doesn't cache exceptions, so if the package is missing the next
    call retries the import (e.g. after the user installs it).
    """
    return import_module("holidays")


def import_holidays_calendar( country: str, years: tuple[int, ...] | list[int], *, subdiv: str | None = None, backend: Any = None,) -> BusinessDayCalendar:
    """Import explicit contiguous holiday years with bounded calendar coverage.

    Backend observed dates outside requested years are clipped, since some
    providers return neighbouring-year observations. Malformed dates reject.
    """
    # Identifier validation: exact str, nonempty after stripping.
    if type(country) is not str or not country.strip():
        raise BackendDataError(_MSG_ID)
    if subdiv is not None and (type(subdiv) is not str or not subdiv.strip()):
        raise BackendDataError(_MSG_ID)

    # Years validation: one pass, with the type check before the range check.
    if not isinstance(years, (tuple, list)) or not years:
        raise BackendDataError(_MSG_YEARS)
    for year in years:
        if type(year) is not int or not 1 <= year <= 9999:
            raise BackendDataError(_MSG_YEARS)

    # Contiguous and unique <=> max - min + 1 == len and no duplicates.
    # This replaces the sort + set + list(range(...)) comparison.
    first_year = min(years)
    last_year = max(years)
    if last_year - first_year + 1 != len(years) or len(set(years)) != len(years):
        raise BackendDataError(_MSG_CONTIG)
    requested = list(range(first_year, last_year + 1))  # Sorted list for the backend call.

    # Coverage bounds built once. Comparing dates runs in C and avoids creating
    # an int per key via .year. Also reused for valid_from / valid_to below.
    lo = date(first_year, 1, 1)
    hi = date(last_year, 12, 31)

    if backend is None:
        try:
            backend = _default_backend()  # Cached after the first successful import.
        except ModuleNotFoundError as exc:
            raise BackendUnavailableError(_MSG_NO_HOLIDAYS, cause=exc) from exc

    try:
        hol_obj = backend.country_holidays(country, subdiv=subdiv, years=requested)
        if not isinstance(hol_obj, Mapping):
            raise BackendDataError(_MSG_MAPPING)

        # Type check at C speed: collect the distinct key types and require
        # them to be exactly {date}. type() is exact, so datetime keys fail.
        if not set(map(type, hol_obj)) <= _DATE_ONLY:
            raise BackendDataError(_MSG_DATE)

        # Clip to the requested coverage; the frozenset is built directly.
        hol_dates = frozenset(d for d in hol_obj if lo <= d <= hi)

        declared_years = getattr(hol_obj, "years", None)
        if declared_years is not None and not set(requested).issubset(declared_years):
            raise BackendDataError(_MSG_COVER)

        weekend = getattr(hol_obj, "weekend", {5, 6})
        if not isinstance(weekend, (set, frozenset, tuple, list)):
            raise BackendDataError(_MSG_WEEK)
        for day in weekend:
            if type(day) is not int or not 0 <= day <= 6:
                raise BackendDataError(_MSG_WEEK)
        weekmask = WeekMask.from_spec(tuple(d not in weekend for d in _WEEKDAYS))

        # Materialised once so a generator is consumed a single time.
        exceptional = tuple(getattr(hol_obj, "weekend_workdays", ()))
        if not set(map(type, exceptional)) <= _DATE_ONLY:
            raise BackendDataError(_MSG_EXC)
        working_days = frozenset(d for d in exceptional if lo <= d <= hi)
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError(f"Failed generating country holidays for {country!r}.", cause=exc) from exc

    return BusinessDayCalendar(holidays=hol_dates, weekmask=weekmask, working_days=working_days, valid_from=lo, valid_to=hi,)


@lru_cache(maxsize=128)
def _cached_holidays_calendar(country, years, subdiv):
    # Default backend only. lru_cache doesn't cache exceptions, so failures are
    # retried and nothing bad is stored.
    return import_holidays_calendar(country, years, subdiv=subdiv)


def cached_holidays_calendar(country: str, years: tuple[int, ...] | list[int], *, subdiv: str | None = None,) -> BusinessDayCalendar:
    """Cached variant of import_holidays_calendar using the default backend.

    Holiday data for a given (country, subdiv, years) doesn't change within a
    process, and generating it dominates the cost of the import. Only safe
    because BusinessDayCalendar is immutable (frozenset fields).
    """
    if isinstance(years, list):
        years = tuple(years)  # Lists aren't hashable; tuples are.
    try:
        hash((country, years, subdiv))
    except TypeError:
        # Unhashable input: skip the cache so normal validation raises BackendDataError.
        return import_holidays_calendar(country, years, subdiv=subdiv)
    return _cached_holidays_calendar(country, years, subdiv)

# Fields that must be present in the payload on the non-pydantic path.
_REQUIRED = ("calendar_id", "name", "effective_from")

@lru_cache(maxsize=1)
def _external_schema():
    """Build the pydantic schema once and reuse it.

    Defining a BaseModel subclass is expensive because pydantic compiles a
    validator each time, so doing it per call would dominate the runtime.
    Raises ModuleNotFoundError if pydantic isn't installed. lru_cache doesn't
    cache exceptions, so a later call after installing pydantic still works.
    """
    pyd = import_module("pydantic")

    class _ExternalCalendarSchema(pyd.BaseModel):
        calendar_id: str
        name: str
        calendar_type: str = "business"
        timezone: str = "UTC"
        weekmask: str | list[bool | int] = "1111100"
        # default_factory gives each instance its own list (no shared mutable default).
        holidays: list[dict[str, Any]] = pyd.Field(default_factory=list)
        effective_from: date
        effective_to: date | None = None
        version: str = "1"
        source: str = "external_import"

    return _ExternalCalendarSchema

def _to_date(value):
    """Accept an exact date, or parse an ISO string (raises ValueError if malformed)."""
    if type(value) is date:  # Fast path: already a date (always true after pydantic).
        return value
    return date.fromisoformat(str(value))

def import_calendar_definition(payload: Mapping[str, Any], *,validate_with_pydantic: bool = False,) -> CalendarDefinition:
    """Validate and convert an external calendar payload dictionary into a :class:`CalendarDefinition`."""
    # Reject anything that isn't a mapping before touching its contents.
    if not isinstance(payload, Mapping):
        raise InvalidCalendarPayloadError("Calendar payload must be a mapping.")

    if validate_with_pydantic:
        # Strict path: full schema validation (types, defaults, date parsing).
        try:
            schema = _external_schema()  # Built once, then served from the cache.
        except ModuleNotFoundError as exc:
            raise BackendUnavailableError("pydantic is required when validate_with_pydantic=True.", cause=exc) from exc
        try:
            # model_validate is the idiomatic entry point. Plain dicts are passed
            # straight through; other mappings are converted once.
            # model_dump() returns a plain dict with defaults filled in.
            raw = payload if type(payload) is dict else dict(payload)
            data: Mapping[str, Any] = schema.model_validate(raw).model_dump()
        except Exception as exc:
            # Any pydantic failure is surfaced as one consistent error type.
            raise InvalidCalendarPayloadError("External calendar payload failed schema validation.", cause=exc) from exc
    else:
        # Default path: only check the three required keys are present.
        # Three `in` lookups are cheaper than building a set of every payload key.
        missing = [key for key in _REQUIRED if key not in payload]
        if missing:
            raise InvalidCalendarPayloadError(f"Missing required calendar fields: {sorted(missing)}.")
        data = payload

    get = data.get  # Bind once; used for every optional field below.

    # Required start date, and optional end date (None means open-ended).
    eff_from = _to_date(data["effective_from"])
    eff_to_raw = get("effective_to")
    eff_to = None if eff_to_raw is None else _to_date(eff_to_raw)

    # One HolidayRule per entry. "name" is required (KeyError if absent);
    # month and day are optional and default to None.
    rules = tuple(HolidayRule(name=str(item["name"]), month=item.get("month"), day=item.get("day")) for item in get("holidays", ()))

    return CalendarDefinition(
        calendar_id=str(data["calendar_id"]),
        name=str(data["name"]),
        # Convert the external wire value to the CalendarType enum.
        calendar_type=CalendarType.from_wire(get("calendar_type", "business")),
        timezone=str(get("timezone", "UTC")),
        # Defaults to Monday-Friday when the payload gives no weekmask.
        weekmask=WeekMask.from_spec(get("weekmask", WeekMask.MON_FRI)),
        holiday_rules=rules,
        # Imports carry no session templates or overrides.
        session_templates=(),
        overrides=(),
        valid_from=eff_from,
        valid_to=eff_to,
        version=str(get("version", "1")),
        # Imported definitions are recorded as confirmed, with their source.
        provenance=CalendarProvenance(
            source=str(get("source", "external_import")),
            status=CalendarStatus.CONFIRMED,
        ),
    )


__all__ = (
    "cached_holidays_calendar",
    "import_calendar_definition",
    "import_holidays_calendar",
)