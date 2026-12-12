from datetime import time, timedelta

import pytest

from commodex.core.calendar.periods.exceptions import IncompatibleResolutionError
from commodex.core.calendar.physical import power_delivery as power
from commodex.core.calendar.physical.common import iter_delivery_intervals
from commodex.core.calendar.types import TimeInterval


@pytest.mark.parametrize(
    ("day", "hours", "half_hours", "quarters"),
    [
        ("2027-03-28", 23, 46, 92),
        ("2027-03-29", 24, 48, 96),
        ("2027-10-31", 25, 50, 100),
    ],
)
def test_gb_elapsed_settlement_acceptance_cases(
    day, hours, half_hours, quarters, physical_metadata, physical_context
):
    convention = power.gb_settlement_convention(**physical_metadata)
    schedule = power.half_hourly_delivery(day, convention, context=physical_context)
    assert schedule.hours == hours and len(schedule.intervals) == half_hours
    assert (
        len(
            power.quarter_hourly_delivery(
                day, convention, context=physical_context
            ).intervals
        )
        == quarters
    )
    assert tuple(i.settlement_period for i in schedule.intervals) == tuple(
        range(1, half_hours + 1)
    )
    assert all(
        a.end == b.start for a, b in zip(schedule.intervals, schedule.intervals[1:])
    )
    assert schedule.intervals[0].start == schedule.period.start
    assert schedule.intervals[-1].end == schedule.period.end


def test_repeated_local_hour_has_distinct_absolute_instants_and_folds(
    physical_metadata, physical_context
):
    convention = power.gb_settlement_convention(**physical_metadata)
    schedule = power.hourly_delivery("2027-10-31", convention, context=physical_context)
    repeated = [i for i in schedule.intervals if i.local_start.naive.hour == 1]
    assert len(repeated) == 2
    assert repeated[0].local_start.naive == repeated[1].local_start.naive
    assert (repeated[0].local_start.fold, repeated[1].local_start.fold) == (0, 1)
    assert repeated[0].start != repeated[1].start


def test_named_peak_and_offpeak_partition_the_explicit_baseload(
    physical_metadata, physical_context
):
    convention = power.create_power_convention(
        "SYNTHETIC.POWER", timezone="UTC", **physical_metadata
    )
    product = power.load_product(
        "SYNTHETIC.MON_FRI_08_20",
        kind="on_peak",
        weekdays=(0, 1, 2, 3, 4),
        time_windows=((time(8), time(20)),),
    )
    base = power.power_delivery("2027-W01", convention, context=physical_context)
    peak = power.power_delivery(
        "2027-W01",
        power.with_load_product(convention, product),
        context=physical_context,
    )
    off = power.power_delivery(
        "2027-W01",
        power.offpeak_complement(convention, product),
        context=physical_context,
    )
    assert (base.hours, peak.hours, off.hours) == (168, 60, 108)
    assert peak.period.eligible_intervals.intersection(
        off.period.eligible_intervals
    ).is_empty()
    assert (
        peak.period.eligible_intervals.union(off.period.eligible_intervals)
        == base.period.eligible_intervals
    )


def test_partial_slot_policy_and_bounded_materialisation(
    physical_metadata, physical_context
):
    convention = power.gb_settlement_convention(**physical_metadata)
    schedule = power.power_delivery("2027-01-01", convention, context=physical_context)
    window = TimeInterval(
        schedule.period.start + timedelta(minutes=15), schedule.period.end
    )
    from commodex.core.calendar.periods.arithmetic import clip_period

    partial = clip_period(schedule.period, window.start, window.end)
    with pytest.raises(IncompatibleResolutionError):
        tuple(iter_delivery_intervals(partial, convention))
    clipped = tuple(iter_delivery_intervals(partial, convention, partial_policy="clip"))
    assert clipped[0].duration == timedelta(minutes=15)
    with pytest.raises(IncompatibleResolutionError):
        power.power_delivery(
            "2027-01-01", convention, context=physical_context, max_intervals=2
        )


def test_non_one_hour_dst_shift(physical_metadata, physical_context):
    convention = power.create_power_convention(
        "SYNTHETIC.LORD_HOWE", timezone="Australia/Lord_Howe", **physical_metadata
    )
    schedule = power.power_delivery("2027-10-03", convention, context=physical_context)
    assert schedule.hours == 23.5 and len(schedule.intervals) == 47


def test_schedules_are_safe_json_roundtrippable(physical_metadata, physical_context):
    from commodex.core.calendar.serialisation import dumps, loads

    convention = power.gb_settlement_convention(**physical_metadata)
    schedule = power.power_delivery("2027-10-31", convention, context=physical_context)
    assert loads(dumps(schedule)) == schedule
