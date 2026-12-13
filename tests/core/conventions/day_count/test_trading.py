from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar.enums import SessionState
from commodex.core.calendar.sessions import (
    SessionCalendar, SessionOverride, SessionSchedule, SessionTemplate,
)
from commodex.core.calendar.types import SessionInterval, TimeInterval, TradingSession
from commodex.core.conventions.day_count import (
    observed_trading_exposure, scheduled_trading_exposure, trading_exposure,
    trading_year_fraction,
)

MON = date(2024, 3, 11)
TUE = date(2024, 3, 12)


def at(hour, minute=0, day=MON):
    return datetime.combine(day, time(hour, minute), UTC)


def segment(start, end, **kwargs):
    return SessionTemplate("test", time(start), time(end), **kwargs)


def exchange(*templates, **kwargs):
    return SessionCalendar("test", kwargs.pop("timezone", "UTC"),
                           (SessionSchedule(templates),), **kwargs)


def test_two_templates_one_date_and_shortened_close():
    cal = exchange(
        segment(8, 12),
        segment(12, 13, state=SessionState.MAINTENANCE, execution_allowed=True),
        segment(13, 17),
        overrides=(SessionOverride("test", MON, close_at=at(15, 30)),),
    )
    result = scheduled_trading_exposure(MON, TUE, calendar=cal)
    assert result.source == "scheduled"
    assert result.trading_dates == 1
    assert result.trading_sessions == result.continuous_sessions == 2
    assert result.trading_hours == Decimal("6.5")
    assert result.trading_minutes == 390
    assert result.continuous_duration == timedelta(minutes=390)
    assert trading_exposure(MON, TUE + timedelta(days=1), calendar=cal).trading_dates == 2


def test_permissions_and_segment_classification():
    cal = exchange(
        segment(8, 9, state=SessionState.AUCTION),
        segment(9, 10, state=SessionState.AUCTION, execution_allowed=True),
        segment(10, 12), segment(12, 13, state=SessionState.BREAK),
        segment(13, 14, segment="tas"), segment(14, 15, execution_allowed=False),
    )
    result = trading_exposure(MON, TUE, calendar=cal)
    assert result.trading_hours == 4
    assert result.trading_sessions == 3
    assert result.auction_sessions == result.continuous_sessions == 1
    assert result.auction_duration == timedelta(hours=1)
    assert result.continuous_duration == timedelta(hours=2)


def test_local_overnight_and_dst_use_exchange_labels_and_utc_duration():
    # Saturday night to Sunday morning spans the New York spring transition.
    cal = exchange(segment(23, 4, open_day_offset=-2, close_day_offset=-1),
                   timezone="America/New_York")
    result = trading_exposure(MON, TUE, calendar=cal)
    assert result.trade_dates == (MON,)
    assert result.overnight_sessions == 1
    assert result.overnight_duration == timedelta(hours=4)
    assert result.trading_hours == 4


def test_external_activity_and_overlapping_halts():
    cal = exchange(
        segment(9, 12), segment(13, 16),
        overrides=(SessionOverride("test", MON, interruptions=(
            TimeInterval(at(10), at(10, 30)),
        )),),
    )
    planned = trading_exposure(MON, TUE, calendar=cal)
    assert planned.trading_minutes == 330
    result = observed_trading_exposure(
        MON, TUE, calendar=cal,
        observed_intervals=[TimeInterval(at(8), at(11)), TimeInterval(at(10), at(15))],
        interruptions=[TimeInterval(at(10, 15), at(10, 45)), TimeInterval(at(13), at(16))],
    )
    assert result.source == "observed"
    assert result.trading_sessions == result.trading_dates == 1
    assert result.trading_minutes == 135
    assert trading_year_fraction(result, planned) == Decimal(135) / 330
    assert trading_year_fraction(result, 270, measure="trading_minutes") == Decimal("0.5")
    assert trading_year_fraction(result, planned, measure="trading_sessions") == Decimal("0.5")
    assert trading_year_fraction(result, 250, measure="trading_dates") == Decimal("0.004")


def test_missing_and_empty_observation_feeds():
    cal = exchange(segment(9, 12))
    with pytest.raises(ValueError, match="requires"):
        observed_trading_exposure(MON, TUE, calendar=cal)
    empty = observed_trading_exposure(MON, TUE, calendar=cal, observed_intervals=[])
    assert empty.trade_dates == ()
    assert empty.trading_hours == empty.trading_sessions == 0
    halted = observed_trading_exposure(
        MON, TUE, calendar=cal, interruptions=[TimeInterval(at(10), at(11))]
    )
    assert halted.trading_hours == 2
    assert halted.trading_sessions == 1
    with pytest.raises(ValueError, match="positive"):
        trading_year_fraction(halted, empty)
    with pytest.raises(ValueError, match="Unknown"):
        trading_year_fraction(halted, 1, measure="business_days")


def test_observed_session_can_extend_beyond_the_schedule():
    cal = exchange(segment(9, 12))
    actual = TradingSession(MON, "test", [SessionInterval(at(9), at(12, 30))])
    result = observed_trading_exposure(MON, TUE, calendar=cal, observed_sessions=[actual])
    assert result.trading_minutes == 210
    assert trading_exposure(MON, TUE, calendar=cal).trading_minutes == 180
    with pytest.raises(ValueError, match="Overlapping"):
        observed_trading_exposure(MON, TUE, calendar=cal, observed_sessions=[actual, actual])
