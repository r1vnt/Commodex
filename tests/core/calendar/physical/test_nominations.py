from dataclasses import replace
from datetime import date, time, timedelta

import pytest

from commodex.core.calendar.periods.exceptions import (
    HistoricalPeriodCoverageError,
    IncompatiblePeriodError,
)
from commodex.core.calendar.physical.gas_days import (
    gas_balancing_periods,
    gas_day,
    uk_gas_convention,
)
from commodex.core.calendar.physical.nominations import (
    NominationRule,
    nomination_schedule,
    renomination_deadlines,
    resolve_nomination_deadline,
)


def test_local_d_minus_one_nomination_and_elapsed_gate_closure_are_distinct(
    physical_metadata, physical_context
):
    convention = uk_gas_convention(**physical_metadata)
    day = gas_day(date(2027, 7, 15), convention, context=physical_context)
    local = NominationRule(
        "SYNTHETIC.D_MINUS_ONE",
        "GB",
        "nomination",
        anchor="delivery_date",
        local_clock=time(14),
        calendar_day_offset=-1,
        **physical_metadata,
    )
    result = resolve_nomination_deadline(
        day, local, convention, context=physical_context
    )
    assert (result.deadline.value.day, result.deadline.value.hour) == (14, 13)
    elapsed = NominationRule(
        "SYNTHETIC.GATE",
        "GB",
        "gate_closure",
        offset=-timedelta(hours=2),
        **physical_metadata,
    )
    assert resolve_nomination_deadline(
        day, elapsed, convention, context=physical_context
    ).deadline == day.start - timedelta(hours=2)


def test_nomination_cycle_counts_labelled_days_and_renominations_are_bounded(
    physical_metadata, physical_context
):
    convention = uk_gas_convention(**physical_metadata)
    schedule = gas_balancing_periods(
        "2027-03-27",
        convention,
        context=physical_context,
        resolution=timedelta(hours=1),
    )
    rule = NominationRule(
        "SYNTHETIC.CYCLE",
        "GB",
        "renomination",
        offset=timedelta(hours=1),
        **physical_metadata,
    )
    assert len(schedule.intervals) == 23
    assert len(nomination_schedule(schedule, (rule,), context=physical_context)) == 1
    deadlines = renomination_deadlines(
        schedule.period,
        rule,
        convention,
        context=physical_context,
        every=timedelta(hours=1),
        stop=schedule.period.end,
    )
    assert len(deadlines) == 22
    with pytest.raises(ValueError):
        renomination_deadlines(
            schedule.period,
            rule,
            convention,
            context=physical_context,
            every=timedelta(hours=1),
            stop=schedule.period.end,
            max_deadlines=1,
        )


def test_deadlines_enforce_operator_and_information_availability(
    physical_metadata, physical_context
):
    convention = uk_gas_convention(**physical_metadata)
    day = gas_day(date(2027, 1, 1), convention, context=physical_context)
    rule = NominationRule(
        "SYNTHETIC.NOMINATION", "GB", "nomination", **physical_metadata
    )
    with pytest.raises(IncompatiblePeriodError):
        resolve_nomination_deadline(
            day, replace(rule, system_id="OTHER"), convention, context=physical_context
        )
    with pytest.raises(HistoricalPeriodCoverageError):
        resolve_nomination_deadline(
            day,
            replace(rule, published_at=physical_context.as_of + timedelta(days=1)),
            convention,
            context=physical_context,
        )
    with pytest.raises(HistoricalPeriodCoverageError):
        resolve_nomination_deadline(
            day, replace(rule, is_projected=True), convention, context=physical_context
        )
