from dataclasses import replace
from datetime import date, time, timedelta

import pytest

from commodex.core.calendar.periods.exceptions import (
    HistoricalPeriodCoverageError,
    IncompatiblePeriodError,
    MissingHistoricalProfileError,
)
from commodex.core.calendar.periods.types import OperationalYearDefinition
from commodex.core.calendar.physical import gas_days as gas
from commodex.core.calendar.tenors import SeasonDefinition


@pytest.mark.parametrize(("month", "hour"), [(1, 5), (7, 4)])
def test_eu_and_uk_boundaries_are_independent_of_midnight(
    month, hour, physical_metadata, physical_context
):
    for factory in (gas.european_gas_convention, gas.uk_gas_convention):
        period = gas.gas_day(
            date(2027, month, 15),
            factory(**physical_metadata),
            context=physical_context,
        )
        assert period.start.value.hour == hour
        assert period.end - period.start == timedelta(days=1)


@pytest.mark.parametrize(
    ("day", "hours"), [(date(2027, 3, 27), 23), (date(2027, 10, 30), 25)]
)
def test_gas_transition_day_uses_elapsed_duration(
    day, hours, physical_metadata, physical_context
):
    from commodex.core.calendar.physical.common import elapsed_hours

    convention = gas.european_gas_convention(**physical_metadata)
    assert (
        elapsed_hours(gas.gas_day(day, convention, context=physical_context)) == hours
    )


def test_gas_period_boundaries_and_balancing_slots(physical_metadata, physical_context):
    convention = gas.uk_gas_convention(**physical_metadata)
    month = gas.gas_month(2027, 3, convention, context=physical_context)
    assert month.start.value.hour == 5 and month.end.value.hour == 4
    assert month.end - month.start == timedelta(hours=743)
    week = gas.gas_week(date(2027, 3, 27), convention, context=physical_context)
    assert week.end - week.start == timedelta(hours=167)
    schedule = gas.gas_balancing_periods(
        "2027-03-27",
        convention,
        context=physical_context,
        resolution=timedelta(hours=1),
    )
    assert len(schedule.intervals) == 23
    assert all(i.delivery_date == date(2027, 3, 27) for i in schedule.intervals)


def test_pipeline_clock_is_explicit_and_custom_labels_can_name_the_end_date(
    physical_metadata, physical_context
):
    convention = gas.north_american_gas_convention(
        "SYNTHETIC.PIPELINE",
        timezone="America/Chicago",
        start_time=time(9),
        day_label="end",
        **physical_metadata,
    )
    result = gas.gas_day(date(2027, 1, 15), convention, context=physical_context)
    assert result.start.value.day == 14 and result.start.value.hour == 15
    assert result.end.value.day == 15


def test_seasons_and_years_are_system_data(physical_metadata, physical_context):
    season = SeasonDefinition("SYNTHETIC.STORAGE.SUMMER", "SUMMER", 4, 1, 9, 30, False)
    annual = OperationalYearDefinition(
        "SYNTHETIC.GAS.YEAR", "gas", 10, 1, start_time=time(5), timezone="Europe/London"
    )
    convention = gas.uk_gas_convention(
        seasons=(season,), operational_years=(annual,), **physical_metadata
    )
    period = gas.gas_season(2027, "SUMMER", convention, context=physical_context)
    assert (period.start.value.month, period.end.value.month) == (4, 10)
    year = gas.gas_year(2027, convention, context=physical_context)
    assert year.start.value.year == 2027 and year.end.value.year == 2028
    with pytest.raises(IncompatiblePeriodError):
        gas.gas_season(2027, "WINTER", convention, context=physical_context)


def test_gas_profile_future_amendments_and_strict_verification_are_rejected(
    physical_metadata, physical_context
):
    convention = gas.uk_gas_convention(**physical_metadata)
    with pytest.raises(HistoricalPeriodCoverageError):
        gas.gas_day(
            date(2027, 1, 1), convention, context=replace(physical_context, strict=True)
        )
    future = replace(
        convention,
        profile=replace(
            convention.profile, published_at=physical_context.as_of + timedelta(days=1)
        ),
    )
    with pytest.raises(MissingHistoricalProfileError):
        gas.gas_day(date(2027, 1, 1), future, context=physical_context)
