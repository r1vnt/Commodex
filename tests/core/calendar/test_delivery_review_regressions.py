"""Valuation review: anchors, historical profile lookup and explicit delivery masks."""

from dataclasses import replace
from datetime import date, time, timedelta

import pytest

from commodex.core.calendar import delivery_periods as d
from commodex.core.calendar import pricing_periods as p
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.periods.exceptions import (
    HistoricalPeriodCoverageError,
    InvalidPricingPeriodError,
    MissingPeriodContextError,
)
from commodex.core.calendar.types import UTCTimestamp, YearMonth


def stamp(value):
    return UTCTimestamp.from_iso(value + "T00:00:00Z")


@pytest.mark.parametrize("token", ["M1", "M2", "M+2", "D+2", "DA", "WE", "BOM", "TOD"])
@pytest.mark.parametrize("as_of", [None, stamp("2026-12-10")])
def test_all_relative_tokens_require_a_tenor_anchor(token, as_of):
    with pytest.raises(MissingPeriodContextError):
        d.parse_period(token, convention="UK_POWER", as_of=as_of)


def profiles():
    first = p.PricingPeriodProfile(
        "CUSTOM.REVIEW",
        "UTC",
        monthly_resolution="calendar",
        version="1",
        effective_from=date(2027, 1, 1),
        published_at=stamp("2026-12-01"),
        recorded_at=stamp("2026-12-01"),
    )
    second = replace(
        first,
        version="2",
        day_boundary=time(6),
        published_at=stamp("2026-12-04"),
        recorded_at=stamp("2026-12-04"),
    )
    registry = p.PeriodRegistry()
    registry.register_many(profiles=(first, second))
    return registry


@pytest.mark.parametrize(
    ("cutoff", "version", "hour"), [("2026-12-03", "1", 0), ("2026-12-05", "2", 6)]
)
def test_convention_and_profile_names_use_identical_historical_resolution(
    cutoff, version, hour
):
    registry = profiles()
    by_convention = d.parse_period(
        "JAN27", convention="CUSTOM.REVIEW", registry=registry, as_of=stamp(cutoff)
    )
    by_profile = d.parse_period(
        "JAN27", profile="CUSTOM.REVIEW", registry=registry, as_of=stamp(cutoff)
    )
    assert by_convention == by_profile
    assert (
        by_convention.profile_version == version
        and by_convention.start.value.hour == hour
    )


def test_reference_and_information_timestamps_have_independent_roles():
    registry = profiles()

    def resolve(reference, cutoff):
        return d.parse_period(
            "M1",
            convention="CUSTOM.REVIEW",
            registry=registry,
            reference_timestamp=stamp(reference),
            as_of=stamp(cutoff),
        )

    old = resolve("2027-01-15", "2026-12-03")
    new = resolve("2027-01-15", "2026-12-05")
    shifted = resolve("2027-02-15", "2026-12-05")
    assert old.tenor == new.tenor == YearMonth(2027, 2)
    assert (old.start.value.hour, new.start.value.hour) == (0, 6)
    assert shifted.tenor == YearMonth(2027, 3) and shifted.as_of == new.as_of


def test_delivery_product_aliases_unknown_names_and_custom_profiles():
    period = d.parse_period("JAN27", convention="UK_POWER", as_of=stamp("2026-12-10"))
    assert (
        d.delivery_schedule(period, product="PEAK").eligible_intervals
        == d.delivery_schedule(period, product="PEAKLOAD").eligible_intervals
    )
    with pytest.raises(InvalidPricingPeriodError):
        d.delivery_schedule(period, product="PEEKLOAD")
    custom = p.DeliveryProfile(
        "CUSTOM.ONE_HOUR",
        kind="custom",
        weekdays=(0, 1, 2, 3, 4),
        time_windows=((time(9), time(10)),),
    )
    assert (
        d.delivery_schedule(
            period, product="DECLARED_CUSTOM", profile=custom
        ).delivery_hours
        == 21
    )
    generic = d.parse_period("JAN27", as_of=stamp("2026-12-10"))
    with pytest.raises(MissingPeriodContextError):
        d.delivery_schedule(generic, product="PEAKLOAD")


@pytest.mark.parametrize(("weekdays", "hours"), [((0,), 96), ((4,), 120), ((), 0)])
def test_baseload_weekday_filters_and_empty_filters_are_not_ignored(weekdays, hours):
    period = d.parse_period("JAN27", convention="UK_POWER", as_of=stamp("2026-12-10"))
    result = d.delivery_schedule(period, weekdays=weekdays)
    assert result.delivery_hours == hours
    assert (
        sum(date(2027, 1, day).weekday() in weekdays for day in range(1, 32)) * 24
        == hours
    )


def test_binding_zero_one_or_two_calendars_never_changes_the_requested_tenor():
    profile = p.PricingPeriodProfile(
        "CUSTOM.BOUND",
        "UTC",
        published_at=stamp("2026-12-01"),
        recorded_at=stamp("2026-12-01"),
    )
    first = BusinessDayCalendar(holidays=(date(2027, 1, 1),))
    second = BusinessDayCalendar(weekmask=(False,) * 7)
    for calendars in ({}, {"FIRST": first}, {"FIRST": first, "SECOND": second}):
        context = p.PricingPeriodContext(
            stamp("2026-12-10"),
            stamp("2026-12-10"),
            period_profile=profile,
            calendars=calendars,
            strict=False,
            unknown_publication="include_unpublished",
        )
        period = p.resolve_pricing_period("JAN27", context=context)
        assert period.tenor == YearMonth(2027, 1) and period.start == stamp(
            "2027-01-01"
        )
    profile = replace(
        profile,
        delivery_profile=p.DeliveryProfile(
            "CUSTOM.BUSINESS",
            weekdays=(0, 1, 2, 3, 4),
            eligibility="business",
            calendar_id="FIRST",
        ),
    )
    filtered = p.resolve_pricing_period(
        "JAN27", context=replace(context, period_profile=profile)
    )
    assert sum(
        (i.duration for i in filtered.eligible_intervals), timedelta()
    ) == timedelta(hours=480)


def test_schedule_cutoff_is_authoritative_and_metadata_roundtrips():
    from commodex.core.calendar.serialisation import dumps, loads

    period = d.parse_period(
        "JAN27",
        convention="UK_POWER",
        reference_timestamp=stamp("2026-12-10"),
        as_of=stamp("2026-12-10"),
    )
    schedule = d.delivery_schedule(period, as_of=period.as_of)
    assert (
        schedule.period == period
        and schedule.reference_timestamp == period.reference_timestamp
    )
    assert schedule.timezone_version == period.timezone_version
    assert loads(dumps(schedule)) == schedule
    for shift in (-1, 1):
        with pytest.raises(HistoricalPeriodCoverageError):
            d.delivery_schedule(period, as_of=period.as_of + timedelta(days=shift))
