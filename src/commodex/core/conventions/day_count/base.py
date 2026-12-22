"""Public scalar calculations and structured exposure dispatch."""

from dataclasses import fields
from datetime import date, datetime
from decimal import Decimal
from inspect import signature

from .actual import _Number, actual_days
from .enums import CountBasis
from .measures import measure
from .registry import DEFAULT_REGISTRY, DayCountRegistry
from .types import DayCountContext, DayCountConvention, DayCountResult

_Convention = DayCountConvention | str | _Number


def _resolve(convention, registry, context, options):
    if context is not None:
        for field in fields(DayCountContext):
            if field.name in ("calendar", "profile", "pricing_context"):
                continue
            value = getattr(context, field.name)
            if value is not None:
                options.setdefault(field.name, value)
    denominator = options.get("denominator")
    if convention is None:
        if denominator is None:
            raise ValueError("Supply a convention or denominator")
        if isinstance(denominator, str):
            convention = options.pop("denominator")
        else:
            convention = "ACT/N"
    if not isinstance(convention, (DayCountConvention, str)):
        if denominator is not None:
            raise ValueError("Duplicate denominator")
        options["denominator"] = convention
        convention = "ACT/N"
    if isinstance(convention, str):
        convention = registry.get(convention)
    # Business-day conventions take their calendar from the context when not given.
    if context is not None and context.calendar is not None and _accepts_calendar(convention):
        options.setdefault("calendar", context.calendar)
    return convention


def _accepts_calendar(definition: DayCountConvention) -> bool:
    try:
        return "calendar" in signature(definition.year_fraction).parameters
    except (TypeError, ValueError):  # uninspectable callable: never inject a calendar
        return False


def _calculate(function, start, end, options):
    try:
        return function(start, end, **options)
    except TypeError:
        # Distinguish invalid options from type errors inside a calculator.
        try:
            signature(function).bind(start, end, **options)
        except TypeError as error:
            raise ValueError(str(error)) from error
        raise


def _count(definition, start, end, options):
    if not options:
        return _calculate(definition.day_count, start, end, options)
    # A coupon frequency or denominator can affect the fraction alone.
    parameters = signature(definition.day_count).parameters
    allowed = parameters.keys() | signature(definition.year_fraction).parameters.keys()
    if unknown := options.keys() - allowed:
        raise ValueError(f"Unexpected day-count options {sorted(unknown)}")
    inputs = {k: v for k, v in options.items() if k in parameters}
    return _calculate(definition.day_count, start, end, inputs)


def year_fraction(
    start: date, end: date, convention: _Convention | None = None, *,
    context: DayCountContext | None = None, registry: DayCountRegistry = DEFAULT_REGISTRY,
    **options,
) -> Decimal:
    """Calculate a signed fraction by name, definition, or numeric ACT/N denominator."""
    definition = _resolve(convention, registry, context, options)
    return _calculate(definition.year_fraction, start, end, options)


def day_count(
    start: date, end: date, convention: _Convention = "ACT/360", *,
    context: DayCountContext | None = None, registry: DayCountRegistry = DEFAULT_REGISTRY,
    **options,
) -> int:
    """Return the signed convention numerator. The default counts actual days."""
    definition = _resolve(convention, registry, context, options)
    return _count(definition, start, end, options)


def exposure(
    start: date | datetime, end: date | datetime, basis: CountBasis | str | None = None, *,
    convention: _Convention | None = None, context: DayCountContext | None = None,
    registry: DayCountRegistry = DEFAULT_REGISTRY, calendar=None, profile=None,
    **options,
) -> DayCountResult:
    """Measure a half-open physical window or report a financial convention.

    For POWER_HOURS pass a Calendar power convention and optional DeliveryProfile,
    or an already resolved delivery schedule. Civil dates denote operational
    labels. Aware datetimes denote exact instants. Explicit inputs override context.
    """
    if basis is None:
        if profile is not None:
            raise ValueError("A delivery profile requires an exposure basis")
        definition = _resolve(convention, registry, context, options)
        if calendar is not None:
            if not _accepts_calendar(definition):
                raise ValueError("Calendar requires an exposure basis or a business-day convention")
            options["calendar"] = calendar
        return DayCountResult(
            definition.convention_id, start, end,
            actual_days=actual_days(start, end),
            convention_days=_count(definition, start, end, options),
            year_fraction=_calculate(definition.year_fraction, start, end, options),
        )
    if convention is not None:
        raise ValueError("Choose either basis or convention")
    context = context or DayCountContext()
    return measure(
        start, end, CountBasis(basis.upper()),
        calendar=context.calendar if calendar is None else calendar,
        profile=context.profile if profile is None else profile,
        pricing_context=context.pricing_context, **options,
    )
