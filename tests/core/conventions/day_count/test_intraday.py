from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from commodex.core.calendar.enums import SessionState
from commodex.core.calendar.sessions import SessionCalendar, SessionSchedule, SessionTemplate
from commodex.core.calendar.types import TimeInterval
from commodex.core.conventions.day_count import (
    IntradayBasis, IntradayResolution, count_intraday_intervals,
    intraday_exposure, iter_intraday_intervals,
)
from commodex.core.units.temporal import power_to_energy

LONDON = ZoneInfo("Europe/London")
START = datetime(2027, 1, 4, 9, tzinfo=UTC)


@pytest.mark.parametrize(("month", "day", "hours"), [(3, 28, 23), (6, 1, 24), (10, 31, 25)])
def test_power_delivery_dst(month, day, hours):
    start = datetime(2027, month, day, tzinfo=LONDON)
    end = start + timedelta(days=1)
    elapsed = intraday_exposure(start, end)
    wall = intraday_exposure(start, end, basis=IntradayBasis.WALL_CLOCK_TIME)
    assert wall.hours == 24
    assert elapsed.hours == wall.elapsed_hours == hours
    assert power_to_energy(100, hours=elapsed.hours).magnitude == 100 * hours
    for step in (5, 15, 30):
        slots = list(iter_intraday_intervals(start, end, f"{step}m"))
        assert len(slots) == elapsed.count(f"{step}m") == hours * 60 // step
        assert sum((slot.duration for slot in slots), timedelta()) == timedelta(hours=hours)


def test_fold_and_utc_projection():
    first = datetime(2027, 10, 31, 1, 30, tzinfo=LONDON)
    second = first.replace(fold=1)
    assert intraday_exposure(first, second).seconds == 3600
    assert intraday_exposure(first, second, basis="wall_clock_time").minutes == 0
    assert intraday_exposure(first.astimezone(UTC), second.astimezone(UTC),
                             basis="wall_clock_time", timezone=LONDON).hours == 0


def test_partial_and_custom_slots():
    end = START + timedelta(minutes=17)
    assert count_intraday_intervals(START, end, IntradayResolution.FIVE_MINUTES) == Decimal("3.4")
    assert [iv.duration for iv in iter_intraday_intervals(START, end, "5m")] == [
        timedelta(minutes=m) for m in (5, 5, 5, 2)
    ]
    tiny = START + timedelta(microseconds=5)
    assert count_intraday_intervals(START, tiny, timedelta(microseconds=2)) == Decimal("2.5")
    assert intraday_exposure(START, tiny).seconds == Decimal("0.000005")
    assert list(iter_intraday_intervals(START, START, "1s")) == []


def span(a, b):
    return TimeInterval(START + timedelta(minutes=a), START + timedelta(minutes=b))


def test_schedule_and_weights_clip_before_measurement():
    end = START + timedelta(hours=1)
    options = dict(schedule=[span(-5, 30), span(20, 40), span(50, 70)],
                   interruptions=[span(15, 25)])
    assert intraday_exposure(START, end, basis="scheduled_time", **options).minutes == 40
    weighted = intraday_exposure(
        START, end, basis="weighted_time", **options,
        weights={span(0, 40): Fraction(1, 3), span(50, 60): 2},
    )
    assert weighted.minutes == 30
    assert weighted.elapsed_hours == 1
    with pytest.raises(ValueError, match="cover"):
        intraday_exposure(START, end, basis="weighted_time", weights={span(0, 1): 1})


def test_trading_time_excludes_break_and_external_halt():
    templates = (
        SessionTemplate("am", time(9), time(10)),
        SessionTemplate("break", time(10), time(11), state=SessionState.MAINTENANCE,
                        execution_allowed=True),
        SessionTemplate("pm", time(11), time(12)),
    )
    calendar = SessionCalendar("test", "UTC", (SessionSchedule(templates),))
    result = intraday_exposure(
        START, START + timedelta(hours=4), basis="trading_time", calendar=calendar,
        interruptions=[span(45, 75)],
    )
    assert result.minutes == 105
    assert result.count("15m") == 7


@pytest.mark.parametrize("basis", ["elapsed_time", "wall_clock_time"])
def test_naive_dates_rejected(basis):
    naive = START.replace(tzinfo=None)
    with pytest.raises(ValueError):
        intraday_exposure(naive, naive, basis=basis)


def test_invalid_resolution_and_missing_inputs():
    with pytest.raises(ValueError):
        count_intraday_intervals(START, START, timedelta())
    for basis in ("scheduled_time", "trading_time"):
        with pytest.raises(ValueError):
            intraday_exposure(START, START, basis=basis)
    with pytest.raises(TypeError):
        intraday_exposure(START, START, basis="weighted_time")
