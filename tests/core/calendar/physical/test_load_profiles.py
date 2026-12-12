from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar.periods.exceptions import (
    HistoricalPeriodCoverageError,
    InvalidPeriodWeightError,
    MissingQuantityProfileError,
)
from commodex.core.calendar.physical import load_profiles as profiles
from commodex.core.calendar.physical import power_delivery as power


def test_relative_profile_preserves_fixed_total_on_long_day(
    physical_metadata, physical_context
):
    from commodex.core.units import Q_

    schedule = power.hourly_delivery(
        "2027-10-31",
        power.gb_settlement_convention(**physical_metadata),
        context=physical_context,
    )
    points = tuple(
        profiles.ProfilePoint(
            i.interval, Decimal(1), "1", physical_context.as_of, physical_context.as_of
        )
        for i in schedule.intervals
    )
    profile = profiles.LoadProfile(
        "SYNTHETIC.UNIFORM", points, "relative_weights", "elapsed"
    )
    result = profiles.apply_load_profile(
        schedule, profile, target_unit="MWh_e", total_quantity=Q_(Decimal(100), "MWh_e")
    )
    assert len(result.quantities) == 25
    assert sum(q.magnitude for q in result.quantities) == 100
    assert result.total_quantity().magnitude == 100


def test_variable_rates_integrate_each_absolute_interval(
    physical_metadata, physical_context
):
    schedule = power.hourly_delivery(
        "2027-03-28",
        power.gb_settlement_convention(**physical_metadata),
        context=physical_context,
    )
    points = tuple(
        profiles.ProfilePoint(
            i.interval,
            Decimal(10 if index < 10 else 20),
            "MW_e",
            physical_context.as_of,
            physical_context.as_of,
        )
        for index, i in enumerate(schedule.intervals)
    )
    result = profiles.apply_load_profile(
        schedule,
        profiles.LoadProfile("SYNTHETIC.VARIABLE", points, "rate"),
        target_unit="MWh_e",
    )
    assert result.total_magnitude == 360
    assert sum(q.magnitude for q in result.quantities) == 360


def test_missing_future_and_projected_profiles_require_explicit_policies(
    physical_metadata, physical_context
):
    schedule = power.hourly_delivery(
        "2027-01-01",
        power.gb_settlement_convention(**physical_metadata),
        context=physical_context,
    )
    point = profiles.ProfilePoint(
        schedule.intervals[0].interval,
        Decimal(10),
        "MW_e",
        physical_context.as_of,
        physical_context.as_of,
    )
    profile = profiles.LoadProfile("SYNTHETIC.PARTIAL", (point,), "rate")
    with pytest.raises(MissingQuantityProfileError):
        profiles.apply_load_profile(schedule, profile, target_unit="MWh_e")
    assert (
        profiles.apply_load_profile(
            schedule, profile, target_unit="MWh_e", missing="zero"
        ).total_magnitude
        == 10
    )
    future = replace(point, published_at=physical_context.as_of + timedelta(days=1))
    with pytest.raises(HistoricalPeriodCoverageError):
        profiles.apply_load_profile(
            schedule,
            replace(profile, points=(future,)),
            target_unit="MWh_e",
            missing="zero",
        )
    projected = replace(profile, points=(replace(point, is_projected=True),))
    with pytest.raises(HistoricalPeriodCoverageError):
        profiles.apply_load_profile(
            schedule, projected, target_unit="MWh_e", missing="zero"
        )
    assert profiles.apply_load_profile(
        schedule, projected, target_unit="MWh_e", missing="zero", allow_projected=True
    ).is_projected


def test_duplicate_absolute_profile_intervals_are_rejected(
    physical_metadata, physical_context
):
    schedule = power.hourly_delivery(
        "2027-01-01",
        power.gb_settlement_convention(**physical_metadata),
        context=physical_context,
    )
    point = profiles.ProfilePoint(
        schedule.intervals[0].interval,
        Decimal(1),
        "1",
        physical_context.as_of,
        physical_context.as_of,
    )
    with pytest.raises(InvalidPeriodWeightError):
        profiles.LoadProfile(
            "DUPLICATE", (point, point), "relative_weights", "per_interval"
        )
