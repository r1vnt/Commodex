from datetime import date
from decimal import Decimal

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.conventions.day_count import (
    DayCountContext,
    day_count,
    day_count_batch,
    exposure_batch,
    year_fraction,
    year_fraction_batch,
)

STARTS = [date(2024, 1, 1), date(2024, 1, 31), date(2024, 3, 1)]
ENDS = [date(2024, 7, 1), date(2024, 2, 29), date(2024, 2, 1)]


def test_year_fraction_batch_matches_scalar_and_keeps_shape():
    out = year_fraction_batch(STARTS, ENDS, "ACT/360")
    assert isinstance(out, list)
    assert out == [year_fraction(s, e, "ACT/360") for s, e in zip(STARTS, ENDS)]
    assert all(isinstance(v, Decimal) for v in out)
    assert out[2] < 0  # reversed row is signed

    as_tuple = year_fraction_batch(tuple(STARTS), tuple(ENDS), "30E/360")
    assert isinstance(as_tuple, tuple)


def test_scalar_broadcast_and_convention_column():
    out = year_fraction_batch(date(2024, 1, 1), ENDS, "ACT/365F")
    assert out == [year_fraction(date(2024, 1, 1), e, "ACT/365F") for e in ENDS]

    conventions = ["ACT/360", "30E/360", "ACT/365F"]
    mixed = year_fraction_batch(STARTS, ENDS, conventions=conventions)
    assert mixed == [year_fraction(s, e, c) for s, e, c in zip(STARTS, ENDS, conventions)]
    with pytest.raises(ValueError, match="Choose"):
        year_fraction_batch(STARTS, ENDS, "ACT/360", conventions=conventions)

    counts = day_count_batch(STARTS, ENDS, conventions=["ACT/360", "30E/360", "ACT/360"])
    assert counts == [day_count(s, e, c) for s, e, c in zip(STARTS, ENDS, ["ACT/360", "30E/360", "ACT/360"])]


def test_options_context_and_business_conventions():
    cal = BusinessDayCalendar(holidays=frozenset({date(2024, 1, 1)}))
    out = year_fraction_batch(STARTS[:1], ENDS[:1], "BUS/252", calendar=cal)
    assert out == [year_fraction(STARTS[0], ENDS[0], "BUS/252", calendar=cal)]
    via_context = year_fraction_batch(STARTS[:1], ENDS[:1], "BUS/252", context=DayCountContext(calendar=cal))
    assert via_context == out
    assert year_fraction_batch(STARTS, ENDS, denominator=365) == [
        year_fraction(s, e, denominator=365) for s, e in zip(STARTS, ENDS)
    ]


def test_error_policies():
    starts = [date(2024, 1, 1), "bad", date(2024, 3, 1)]
    with pytest.raises(Exception):
        year_fraction_batch(starts, ENDS, "ACT/360")
    masked = year_fraction_batch(starts, ENDS, "ACT/360", error_policy="mask")
    assert masked[1] is None and masked[0] == year_fraction(STARTS[0], ENDS[0], "ACT/360")
    collected = year_fraction_batch(starts, ENDS, "ACT/360", error_policy="collect")
    assert [issue.index for issue in collected.errors] == [1]


def test_exposure_batch():
    results = exposure_batch(STARTS, ENDS, convention="30E/360")
    assert [r.convention_days for r in results] == [day_count(s, e, "30E/360") for s, e in zip(STARTS, ENDS)]
    calendar_days = exposure_batch(STARTS[:2], ENDS[:2], "CALENDAR_DAYS")
    assert [r.actual_days for r in calendar_days] == [182, 29]
