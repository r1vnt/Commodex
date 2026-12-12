"""Explicit anchor semantics, business ordinals and auditable eligibility."""

from dataclasses import FrozenInstanceError
from datetime import date, timedelta

import pytest

from commodex.core.calendar import business_days as b
from commodex.core.calendar.exceptions import (
    DateOutOfRangeError,
    DateOverflowError,
    InvalidOffsetError,
    NoBusinessDayError,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarProvenance,
    DateRange,
    UTCTimestamp,
    WeekMask,
    YearMonth,
)

FRIDAY = date(2026, 12, 11)
SATURDAY = date(2026, 12, 12)
MONDAY = date(2026, 12, 14)


def test_all_requested_interfaces_are_public():
    expected = [
        "is_business_day",
        "is_non_business_day",
        "is_first_business_day",
        "is_last_business_day",
        "is_business_month_start",
        "is_business_month_end",
        "is_business_quarter_start",
        "is_business_quarter_end",
        "is_business_half_year_start",
        "is_business_half_year_end",
        "is_business_year_start",
        "is_business_year_end",
        "classify_business_day",
        "explain_business_day",
        "next_business_day",
        "previous_business_day",
        "next_or_same_business_day",
        "previous_or_same_business_day",
        "nearest_business_day",
        "first_business_day",
        "last_business_day",
        "nth_business_day",
        "nth_business_day_from_end",
        "next_business_month",
        "previous_business_month",
        "add_business_days",
        "subtract_business_days",
        "offset_business_days",
        "add_business_weeks",
        "business_day_distance",
        "signed_business_day_distance",
        "business_day_offset_from_anchor",
        "business_day_offset_to_anchor",
        "business_day_of_week",
        "business_day_of_month",
        "business_day_of_quarter",
        "business_day_of_half_year",
        "business_day_of_year",
        "nth_business_day_of_week",
        "nth_business_day_of_month",
        "nth_business_day_of_quarter",
        "nth_business_day_of_half_year",
        "nth_business_day_of_year",
        "nth_last_business_day_of_month",
        "nth_last_business_day_of_quarter",
        "nth_last_business_day_of_year",
        "remaining_business_days_in_week",
        "remaining_business_days_in_month",
        "remaining_business_days_in_quarter",
        "remaining_business_days_in_year",
    ]
    assert set(expected) <= set(b.__all__)
    assert all(callable(getattr(b, name)) for name in expected)


def test_requested_two_day_example_and_separate_navigation():
    assert b.add_business_days(FRIDAY, 2) == date(2026, 12, 15)
    assert b.next_business_day(FRIDAY) == MONDAY
    assert b.next_or_same_business_day(FRIDAY) == FRIDAY
    assert b.previous_business_day(FRIDAY) == date(2026, 12, 10)
    assert b.previous_or_same_business_day(FRIDAY) == FRIDAY
    assert b.next_or_same_business_day(SATURDAY) == MONDAY
    assert b.previous_or_same_business_day(SATURDAY) == FRIDAY
    assert b.offset_business_days(FRIDAY, 2) == date(2026, 12, 15)
    assert b.signed_business_day_distance(FRIDAY, MONDAY) == 1
    assert b.signed_business_day_distance(MONDAY, FRIDAY) == -1
    with pytest.raises(TypeError):
        b.next_business_day(FRIDAY, include_start=True)
    with pytest.raises(TypeError):
        b.previous_business_day(FRIDAY, include_start=True)


def test_three_anchor_treatments_produce_distinct_results():
    assert b.add_business_days(SATURDAY, 1, anchor_treatment="count") == MONDAY
    assert b.add_business_days(SATURDAY, 1, anchor_treatment="adjust") == date(
        2026, 12, 15
    )
    assert b.add_business_days(
        SATURDAY, -1, anchor_treatment="adjust", anchor_convention="preceding"
    ) == date(2026, 12, 10)
    with pytest.raises(InvalidOffsetError, match="anchor"):
        b.add_business_days(SATURDAY, 1, anchor_treatment="reject")
    with pytest.raises(InvalidOffsetError):
        b.add_business_days(
            SATURDAY, 1, anchor_treatment="adjust", anchor_convention="unadjusted"
        )
    holiday = b.BusinessDayCalendar(holidays=frozenset((MONDAY,)))
    assert b.add_business_days(MONDAY, 1, holiday) == date(2026, 12, 15)
    assert b.add_business_days(MONDAY, 1, holiday, anchor_treatment="adjust") == date(
        2026, 12, 16
    )
    assert holiday.offset(MONDAY, 1, anchor_treatment="adjust") == date(2026, 12, 16)


def test_zero_offset_policies_are_explicit():
    assert b.add_business_days(FRIDAY, 0) == FRIDAY
    assert b.add_business_days(SATURDAY, 0) == SATURDAY
    assert b.add_business_days(SATURDAY, 0, zero_policy="following") == MONDAY
    assert b.add_business_days(SATURDAY, 0, anchor_treatment="adjust") == MONDAY
    with pytest.raises(NoBusinessDayError):
        b.add_business_days(SATURDAY, 0, zero_policy="raise")
    with pytest.raises(InvalidOffsetError):
        b.add_business_days(SATURDAY, 0, anchor_treatment="reject")
    assert b.add_business_days(FRIDAY, 0, anchor_treatment="reject") == FRIDAY


def test_inverse_offset_from_closed_and_open_anchors():
    for original in (FRIDAY, SATURDAY, MONDAY):
        for offset in (-10, -1, 1, 10):
            target = b.business_day_offset_from_anchor(original, offset)
            assert b.business_day_offset_to_anchor(original, target) == offset
    assert b.business_day_offset_to_anchor(FRIDAY, FRIDAY) == 0
    with pytest.raises(InvalidOffsetError):
        b.business_day_offset_to_anchor(FRIDAY, SATURDAY)


def test_nominal_business_week_units():
    assert b.add_business_weeks(FRIDAY, 1) == b.add_business_days(FRIDAY, 5)
    assert b.add_business_weeks(FRIDAY, -1) == b.add_business_days(FRIDAY, -5)
    six = b.BusinessDayCalendar(weekmask=WeekMask.MON_SAT)
    assert b.add_business_weeks(FRIDAY, 1, six) == b.add_business_days(FRIDAY, 6, six)
    changing = b.BusinessDayCalendar(weekmask_changes=((MONDAY, WeekMask.ALL_DAYS),))
    with pytest.raises(InvalidOffsetError, match="Changing"):
        b.add_business_weeks(FRIDAY, 1, changing)
    assert b.add_business_weeks(
        FRIDAY, 1, changing, days_per_week=5
    ) == b.add_business_days(FRIDAY, 5, changing)
    with pytest.raises(InvalidOffsetError, match="Opaque"):
        b.add_business_weeks(FRIDAY, 1, lambda day: True)


def test_eligibility_explanations_historical_masks_and_exceptions():
    changed = b.BusinessDayCalendar(
        weekmask=WeekMask.MON_FRI,
        weekmask_changes=((date(2026, 12, 1), WeekMask.SUN_THU),),
        working_days=frozenset((FRIDAY,)),
        closures=frozenset((MONDAY,)),
    )
    working = b.explain_business_day(FRIDAY, changed)
    assert (
        working.is_business_day and working.classification == "exceptional_working_day"
    )
    assert (
        working.weekmask == WeekMask.SUN_THU
        and working.weekmask_effective_from == date(2026, 12, 1)
    )
    assert any("Historical weekmask" in reason for reason in working.reasons)
    assert b.classify_business_day(MONDAY, changed) == "emergency_closure"
    assert b.classify_business_day(SATURDAY) == "weekend"
    assert b.classify_business_day(MONDAY, holidays=[MONDAY]) == "holiday"
    assert b.classify_business_day(FRIDAY) == "business_day"
    assert b.is_non_business_day(SATURDAY)
    assert b.explain_business_day(SATURDAY, include_details=False) is False
    opaque = b.explain_business_day(FRIDAY, lambda day: False)
    assert opaque.classification == "calendar_closed" and opaque.weekmask is None
    assert any("unavailable" in reason for reason in opaque.reasons)
    with pytest.raises(FrozenInstanceError):
        working.classification = "changed"


def test_historical_override_explanations_do_not_disclose_future_notices():
    published = UTCTimestamp.from_iso("2026-12-12T12:00:00Z")
    closure = CalendarOverride(MONDAY, "Synthetic emergency", published_at=published)
    definition = CalendarDefinition(
        "BUSINESS.TEST",
        "Synthetic",
        "business",
        "UTC",
        WeekMask.MON_FRI,
        (),
        (),
        (closure,),
        date(2020, 1, 1),
        None,
        "1",
        CalendarProvenance("Synthetic"),
    )
    before = definition.snapshot(UTCTimestamp.from_iso("2026-12-11T12:00:00Z"))
    after = definition.snapshot(UTCTimestamp.from_iso("2026-12-13T12:00:00Z"))
    old = b.explain_business_day(MONDAY, before)
    new = b.explain_business_day(MONDAY, after)
    assert old.is_business_day and old.override_reasons == ()
    assert not new.is_business_day and new.override_reasons == ("Synthetic emergency",)
    assert new.holiday_names == ("Synthetic emergency",)
    assert new.calendar_id == "BUSINESS.TEST" and new.calendar_version == "1"


def test_provider_failures_propagate_from_explanations():
    class Broken:
        weekmask = WeekMask.MON_FRI

        def is_business_day(self, day):
            return True

        def is_holiday(self, day):
            raise RuntimeError("backend failure")

    with pytest.raises(RuntimeError, match="backend failure"):
        b.explain_business_day(FRIDAY, Broken())


def test_month_navigation_and_reverse_ordinals():
    assert b.next_business_month(FRIDAY) == date(2027, 1, 1)
    assert b.previous_business_month(FRIDAY) == date(2026, 11, 30)
    assert b.nth_business_day_from_end(YearMonth(2026, 12), 2) == date(2026, 12, 30)
    assert b.nth_last_business_day_of_month(2026, 12, 2) == date(2026, 12, 30)
    assert b.nth_last_business_day_of_quarter(2026, 4, 2) == date(2026, 12, 30)
    assert b.nth_last_business_day_of_year(2026, 2) == date(2026, 12, 30)
    with pytest.raises(NoBusinessDayError):
        b.nth_business_day(DateRange(FRIDAY, MONDAY), 10**20)


def test_period_start_end_identification():
    assert b.is_first_business_day(date(2027, 5, 3))
    assert b.is_business_month_start(date(2027, 5, 3))
    assert not b.is_business_month_start(date(2027, 5, 1))
    assert b.is_last_business_day(date(2027, 5, 31))
    assert b.is_business_quarter_start(date(2027, 4, 1))
    assert not b.is_business_quarter_start(date(2027, 5, 3))
    assert b.is_business_half_year_start(date(2027, 7, 1))
    assert b.is_business_half_year_end(date(2027, 6, 30))
    assert not b.is_business_half_year_end(date(2027, 5, 31))
    assert b.is_business_year_start(date(2027, 1, 1))
    assert b.is_last_business_day(date(2027, 12, 31), period=2027)


def test_ordinals_inverse_nth_and_remaining_counts():
    day = date(2027, 5, 19)
    assert b.business_day_of_week(day) == 3
    assert b.nth_business_day_of_week(day, 3) == day
    assert b.business_day_of_month(day) == 13
    assert b.nth_business_day_of_month(day, n=b.business_day_of_month(day)) == day
    assert b.nth_business_day_of_quarter(day, n=b.business_day_of_quarter(day)) == day
    assert (
        b.nth_business_day_of_half_year(day, n=b.business_day_of_half_year(day)) == day
    )
    assert b.nth_business_day_of_year(day, b.business_day_of_year(day)) == day
    assert b.nth_business_day_of_half_year(2027, 2, 1) == date(2027, 7, 1)
    assert b.remaining_business_days_in_week(day) == 2
    assert b.remaining_business_days_in_week(day, include_day=True) == 3
    assert b.remaining_business_days_in_month(day) == 8
    assert b.remaining_business_days_in_week(day + timedelta(days=3)) == 0
    assert b.remaining_business_days_in_quarter(day) == b.business_days_between(
        day, date(2027, 6, 30), include_start=False, include_end=True
    )
    assert b.remaining_business_days_in_year(day) == b.business_days_between(
        day, date(2027, 12, 31), include_start=False, include_end=True
    )
    with pytest.raises(InvalidOffsetError):
        b.business_day_of_month(SATURDAY)


def test_historical_workweek_change_is_applied_during_offset():
    calendar = b.BusinessDayCalendar(
        weekmask_changes=((date(2027, 1, 1), WeekMask.ALL_DAYS),)
    )
    assert b.add_business_days(date(2026, 12, 31), 3, calendar) == date(2027, 1, 3)
    assert b.subtract_business_days(date(2027, 1, 3), 3, calendar) == date(2026, 12, 31)


def test_coverage_and_no_eligible_dates_never_project_implicitly():
    closed = b.BusinessDayCalendar(weekmask=WeekMask.from_spec("0000000"))
    with pytest.raises(NoBusinessDayError):
        b.next_or_same_business_day(FRIDAY, closed, max_search_days=3)
    with pytest.raises(NoBusinessDayError):
        b.add_business_days(FRIDAY, 1, closed, max_search_days=3)
    limited = b.BusinessDayCalendar(valid_from=FRIDAY, valid_to=FRIDAY)
    with pytest.raises(NoBusinessDayError):
        b.add_business_days(FRIDAY, 1, limited)
    with pytest.raises(DateOutOfRangeError):
        b.business_day_of_month(FRIDAY, limited)
    assert b.nth_last_business_day_of_year(9999) <= date.max
    with pytest.raises(DateOverflowError):
        b.next_business_month(date.max)


@pytest.mark.parametrize(
    "calculate",
    [
        lambda: b.add_business_days(SATURDAY, 1, anchor_treatment="guess"),
        lambda: b.nth_business_day_from_end(2027, 0),
        lambda: b.nth_last_business_day_of_year(2027, -1),
        lambda: b.nth_business_day_of_half_year(2027, 3),
        lambda: b.nth_business_day_of_half_year(FRIDAY, 1),
        lambda: b.add_business_weeks(FRIDAY, True),
        lambda: b.add_business_weeks(FRIDAY, 1.5),
        lambda: b.add_business_weeks(FRIDAY, 1, days_per_week=0),
        lambda: b.add_business_days(FRIDAY, 10**30),
        lambda: b.explain_business_day(FRIDAY, include_details=1),
        lambda: b.remaining_business_days_in_month(FRIDAY, include_day=1),
    ],
)
def test_invalid_extension_parameters(calculate):
    with pytest.raises((TypeError, ValueError)):
        calculate()
