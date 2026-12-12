"""Optional holiday, dateutil recurrence, and Pydantic schema import adapters."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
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


def import_holidays_calendar(
    country: str,
    years: tuple[int, ...] | list[int],
    *,
    subdiv: str | None = None,
    backend: Any = None,
) -> BusinessDayCalendar:
    """Import explicit contiguous holiday years with bounded calendar coverage.

    Backend observed dates outside requested years are clipped, since some
    providers return neighbouring-year observations. Malformed dates reject.
    """
    if (
        type(country) is not str
        or not country.strip()
        or (subdiv is not None and (type(subdiv) is not str or not subdiv.strip()))
    ):
        raise BackendDataError(
            "Country and optional subdivision must be nonempty identifiers."
        )
    if (
        not isinstance(years, (tuple, list))
        or not years
        or any(type(year) is not int or not 1 <= year <= 9999 for year in years)
    ):
        raise BackendDataError("Supply explicit valid holiday years.")
    requested = sorted(set(years))
    if len(requested) != len(years) or requested != list(
        range(requested[0], requested[-1] + 1)
    ):
        raise BackendDataError(
            "Holiday years must be unique and contiguous; gaps cannot be represented as covered dates."
        )
    if backend is None:
        try:
            backend = import_module("holidays")
        except ModuleNotFoundError as exc:
            raise BackendUnavailableError(
                "holidays package is not installed; install commodex[calendars] to use this adapter.",
                cause=exc,
            ) from exc
    try:
        hol_obj = backend.country_holidays(country, subdiv=subdiv, years=requested)
        if not isinstance(hol_obj, Mapping):
            raise BackendDataError(
                "Holiday backend must return a date-to-name mapping."
            )
        dates = tuple(hol_obj.keys())
        if any(type(day) is not date for day in dates):
            raise BackendDataError("Holiday backend returned a malformed date.")
        declared_years = getattr(hol_obj, "years", None)
        if declared_years is not None and not set(requested) <= set(declared_years):
            raise BackendDataError("Holiday backend did not cover all requested years.")
        hol_dates = frozenset(day for day in dates if day.year in requested)
        weekend = getattr(hol_obj, "weekend", {5, 6})
        if not isinstance(weekend, (set, frozenset, tuple, list)) or any(
            type(day) is not int or not 0 <= day <= 6 for day in weekend
        ):
            raise BackendDataError(
                "Holiday backend returned unsupported working-week metadata."
            )
        weekmask = WeekMask.from_spec(tuple(day not in weekend for day in range(7)))
        exceptional = tuple(getattr(hol_obj, "weekend_workdays", ()))
        if any(type(day) is not date for day in exceptional):
            raise BackendDataError(
                "Holiday backend returned malformed exceptional working dates."
            )
        working_days = frozenset(day for day in exceptional if day.year in requested)
    except BackendDataError:
        raise
    except Exception as exc:
        raise BackendDataError(
            f"Failed generating country holidays for {country!r}.", cause=exc
        ) from exc
    return BusinessDayCalendar(
        holidays=hol_dates,
        weekmask=weekmask,
        working_days=working_days,
        valid_from=date(requested[0], 1, 1),
        valid_to=date(requested[-1], 12, 31),
    )


def import_calendar_definition(
    payload: Mapping[str, Any],
    *,
    validate_with_pydantic: bool = False,
) -> CalendarDefinition:
    """Validate and convert an external calendar payload dictionary into a :class:`CalendarDefinition`."""
    if not isinstance(payload, Mapping):
        raise InvalidCalendarPayloadError("Calendar payload must be a mapping.")
    if validate_with_pydantic:
        try:
            pyd = import_module("pydantic")
        except ModuleNotFoundError as exc:
            raise BackendUnavailableError(
                "pydantic is required when validate_with_pydantic=True.", cause=exc
            ) from exc

        class _ExternalCalendarSchema(pyd.BaseModel):
            calendar_id: str
            name: str
            calendar_type: str = "business"
            timezone: str = "UTC"
            weekmask: str | list[bool | int] = "1111100"
            holidays: list[dict[str, Any]] = pyd.Field(default_factory=list)
            effective_from: date
            effective_to: date | None = None
            version: str = "1"
            source: str = "external_import"

        try:
            validated = _ExternalCalendarSchema(**dict(payload))
        except Exception as exc:
            raise InvalidCalendarPayloadError(
                "External calendar payload failed schema validation.", cause=exc
            ) from exc
        data: Mapping[str, Any] = validated.model_dump()
    else:
        required = {"calendar_id", "name", "effective_from"}
        missing = required - set(payload)
        if missing:
            raise InvalidCalendarPayloadError(
                f"Missing required calendar fields: {sorted(missing)}."
            )
        data = payload

    eff_from = (
        data["effective_from"]
        if type(data["effective_from"]) is date
        else date.fromisoformat(str(data["effective_from"]))
    )
    eff_to_raw = data.get("effective_to")
    eff_to = (
        None
        if eff_to_raw is None
        else (
            eff_to_raw
            if type(eff_to_raw) is date
            else date.fromisoformat(str(eff_to_raw))
        )
    )
    rules = tuple(
        HolidayRule(
            name=str(item["name"]),
            month=item.get("month"),
            day=item.get("day"),
        )
        for item in data.get("holidays", ())
    )
    return CalendarDefinition(
        calendar_id=str(data["calendar_id"]),
        name=str(data["name"]),
        calendar_type=CalendarType.from_wire(data.get("calendar_type", "business")),
        timezone=str(data.get("timezone", "UTC")),
        weekmask=WeekMask.from_spec(data.get("weekmask", WeekMask.MON_FRI)),
        holiday_rules=rules,
        session_templates=(),
        overrides=(),
        valid_from=eff_from,
        valid_to=eff_to,
        version=str(data.get("version", "1")),
        provenance=CalendarProvenance(
            source=str(data.get("source", "external_import")),
            status=CalendarStatus.CONFIRMED,
        ),
    )


__all__ = ("import_calendar_definition", "import_holidays_calendar")
