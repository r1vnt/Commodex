"""Product session qualification, designated overnight dates and trading rolls."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from commodex.core.calendar import trading_days as t
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.enums import CalendarStatus, SessionState
from commodex.core.calendar.exceptions import (
    InvalidOffsetError,
    InvalidSessionError,
    NoBusinessDayError,
    SessionDataUnavailableError,
    UnconfirmedCalendarError,
)
from commodex.core.calendar.sessions import (
    SessionCalendar,
    SessionOverride,
    SessionSchedule,
    SessionTemplate,
)
from commodex.core.calendar.types import (
    CalendarProvenance,
    DateRange,
    TimeInterval,
    UTCTimestamp,
    YearMonth,
)

D = date(2027, 1, 4)
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def source(status=CalendarStatus.CONFIRMED, published=PUB):
    return CalendarProvenance(
        "Synthetic product schedule",
        source_version="1",
        published_at=UTCTimestamp(published),
        status=status,
    )


def template(**options):
    return SessionTemplate("synthetic", time(9), time(17), **options)


def calendar(templates=None, **options):
    values = {
        "calendar_id": "TRADING.TEST.PRODUCT",
        "timezone": "UTC",
        "schedules": (
            SessionSchedule(
                (template(),) if templates is None else templates, provenance=source()
            ),
        ),
    }
    values.update(options)
    return SessionCalendar(**values)


def instant(day=D, hour=10):
    return UTCTimestamp(datetime.combine(day, time(hour), UTC))


def test_all_requested_apis_are_exported():
    names = [
        "is_trading_day",
        "is_non_trading_day",
        "next_trading_day",
        "previous_trading_day",
        "next_or_same_trading_day",
        "previous_or_same_trading_day",
        "add_trading_days",
        "subtract_trading_days",
        "trading_day_distance",
        "count_trading_days",
        "first_trading_day",
        "last_trading_day",
        "nth_trading_day",
        "trading_day_of_month",
        "trading_day_of_quarter",
        "trading_day_of_year",
        "first_trading_day_of_month",
        "last_trading_day_of_month",
        "first_trading_day_of_quarter",
        "last_trading_day_of_quarter",
        "first_trading_day_of_year",
        "last_trading_day_of_year",
        "trading_date_range",
        "remaining_trading_days",
        "trade_date_for_timestamp",
        "trading_day_index",
    ]
    assert set(names) <= set(t.__all__) and all(
        callable(getattr(t, name)) for name in names
    )


def test_business_date_does_not_establish_product_trading_eligibility():
    assert BusinessDayCalendar().is_business_day(D)
    maintenance = calendar(
        (template(state=SessionState.MAINTENANCE, execution_allowed=True),)
    )
    assert not t.is_trading_day(D, maintenance)
    assert t.is_non_trading_day(D, maintenance)
    assert not t.is_trading_day(
        D, calendar((template(state=SessionState.BREAK, execution_allowed=True),))
    )
    assert not t.is_trading_day(
        D, calendar((template(state=SessionState.HALTED, execution_allowed=True),))
    )
    with pytest.raises(TypeError, match="business-day"):
        t.is_trading_day(D, BusinessDayCalendar())


def test_preopen_and_product_specific_auction_policy():
    preopen = calendar((template(state=SessionState.PRE_OPEN),))
    assert not t.is_trading_day(D, preopen)
    assert t.is_trading_day(
        D, preopen, policy=t.TradingDayPolicy(include_pre_open=True)
    )
    auction = calendar((template(state=SessionState.AUCTION),))
    assert not t.is_trading_day(D, auction)
    assert t.is_trading_day(D, auction, policy=t.TradingDayPolicy(auctions="include"))
    executable = calendar(
        (template(state=SessionState.AUCTION, execution_allowed=True),)
    )
    assert t.is_trading_day(D, executable)
    assert not t.is_trading_day(
        D, executable, policy=t.TradingDayPolicy(auctions="exclude")
    )


def test_late_open_shortened_session_and_interruptions():
    early = SessionOverride(
        "TRADING.TEST.PRODUCT", D, close_at=instant(hour=10), provenance=source()
    )
    shortened = calendar(overrides=(early,))
    assert t.is_trading_day(D, shortened)
    assert not t.is_trading_day(
        D, shortened, policy=t.TradingDayPolicy(minimum_duration=timedelta(hours=2))
    )
    late = replace(early, close_at=None, open_at=instant(hour=16))
    assert t.is_trading_day(D, calendar(overrides=(late,)))
    interrupted = SessionOverride(
        "TRADING.TEST.PRODUCT",
        D,
        interruptions=(TimeInterval(instant(hour=9), instant(hour=17)),),
        provenance=source(),
    )
    assert not t.is_trading_day(D, calendar(overrides=(interrupted,)))


def test_effective_emergency_and_product_level_closures():
    notice = source(published=PUB + timedelta(days=1))
    closure = SessionOverride("TRADING.TEST.PRODUCT", D, closed=True, provenance=notice)
    closed = calendar(overrides=(closure,))
    assert t.is_trading_day(D, closed, as_of=PUB)
    assert not t.is_trading_day(D, closed, as_of=PUB + timedelta(days=2))
    other_product = calendar(calendar_id="TRADING.TEST.OTHER")
    assert t.is_trading_day(D, other_product)
    assert t.next_trading_day(D, closed) == D + timedelta(days=1)


def test_missing_data_is_strict_and_explicit_fallback_retains_warning():
    missing = calendar(schedules=())
    with pytest.raises(SessionDataUnavailableError):
        t.is_trading_day(D, missing)
    with pytest.raises(SessionDataUnavailableError):
        t.add_trading_days(D, 0, missing)
    with pytest.raises(SessionDataUnavailableError):
        t.trade_date_for_timestamp(instant(), missing)
    unmapped = t.trade_date_for_timestamp(
        instant(), missing, policy=t.TradingDayPolicy(missing_data="closed")
    )
    assert unmapped.value is None and unmapped.warnings
    result = t.is_trading_day(
        D, missing, policy=t.TradingDayPolicy(missing_data="closed")
    )
    assert isinstance(result, t.TradingDayResult) and result.value is False
    assert (
        result.warnings
        and result.qualifications[0].reason == "missing_data_assumed_closed"
    )
    with pytest.raises(TypeError, match="value"):
        bool(result)
    with pytest.raises(NoBusinessDayError):
        t.next_trading_day(
            D,
            missing,
            policy=t.TradingDayPolicy(missing_data="closed"),
            max_search_days=3,
        )


@pytest.mark.parametrize(
    "status", [CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL]
)
def test_projection_requires_explicit_authorisation_and_returns_status(status):
    projected = calendar(
        schedules=(SessionSchedule((template(),), provenance=source(status)),)
    )
    with pytest.raises(UnconfirmedCalendarError):
        t.is_trading_day(D, projected)
    result = t.is_trading_day(
        D, projected, policy=t.TradingDayPolicy(allow_projected=True)
    )
    assert result.value is True and result.is_projected
    assert result.qualifications[0].status == status
    qualification = t.qualify_trading_day(
        D, projected, policy=t.TradingDayPolicy(allow_projected=True)
    )
    assert bool(qualification) and qualification.is_projected
    with pytest.raises(FrozenInstanceError):
        qualification.eligible = False


def test_projected_complete_closure_preserves_notice_status():
    closure = SessionOverride(
        "TRADING.TEST.PRODUCT",
        D,
        closed=True,
        provenance=source(CalendarStatus.PROJECTED),
    )
    cal = calendar(overrides=(closure,))
    with pytest.raises(UnconfirmedCalendarError):
        t.is_trading_day(D, cal)
    result = t.is_trading_day(D, cal, policy=t.TradingDayPolicy(allow_projected=True))
    assert result.value is False and result.is_projected
    assert result.qualifications[0].status == CalendarStatus.PROJECTED


def test_overnight_hours_map_to_one_designated_trade_date():
    overnight = SessionTemplate("overnight", time(18), time(17), open_day_offset=-1)
    cal = calendar((overnight,))
    sunday = D - timedelta(days=1)
    assert not t.is_trading_day(sunday, cal) and t.is_trading_day(D, cal)
    assert t.trade_date_for_timestamp(instant(day=sunday, hour=19), cal) == D
    assert t.trade_date_for_timestamp(instant(hour=10), cal) == D
    assert t.trade_date_for_timestamp(instant(hour=17), cal) is None
    assert t.count_trading_days(sunday, D + timedelta(days=1), calendar=cal) == 1
    assert t.trading_date_range(sunday, D + timedelta(days=1), calendar=cal) == (D,)


def test_navigation_and_arithmetic_use_qualified_trade_labels():
    closure = SessionOverride(
        "TRADING.TEST.PRODUCT", D + timedelta(days=1), closed=True, provenance=source()
    )
    cal = calendar(overrides=(closure,))
    assert t.next_trading_day(D, cal) == D + timedelta(days=2)
    assert t.previous_trading_day(D, cal) == date(2027, 1, 1)
    assert (
        t.next_or_same_trading_day(D, cal)
        == t.previous_or_same_trading_day(D, cal)
        == D
    )
    assert t.add_trading_days(D, 2, cal) == D + timedelta(days=3)
    assert t.subtract_trading_days(D + timedelta(days=3), 2, cal) == D
    assert t.trading_day_distance(D, D + timedelta(days=3), cal) == 2
    assert t.trading_day_distance(D + timedelta(days=3), D, cal) == -2
    closed = D + timedelta(days=1)
    assert t.add_trading_days(
        closed, 1, cal, anchor_treatment="adjust"
    ) == D + timedelta(days=3)
    with pytest.raises(InvalidOffsetError):
        t.add_trading_days(closed, 1, cal, anchor_treatment="reject")


def test_period_ordinals_remaining_days_and_indexes():
    cal = calendar()
    span = DateRange(date(2027, 1, 1), date(2027, 2, 1))
    dates = t.trading_date_range(span, calendar=cal)
    assert t.first_trading_day(span, cal) == dates[0] == date(2027, 1, 1)
    assert t.last_trading_day(span, cal) == dates[-1] == date(2027, 1, 29)
    assert t.nth_trading_day(span, 2, cal) == D
    assert t.nth_trading_day(YearMonth(2027, 1), -1, cal) == dates[-1]
    assert (
        t.trading_day_of_month(D, cal)
        == t.trading_day_of_quarter(D, cal)
        == t.trading_day_of_year(D, cal)
        == 2
    )
    assert t.first_trading_day_of_month(2027, 1, calendar=cal) == dates[0]
    assert t.last_trading_day_of_month(D, calendar=cal) == dates[-1]
    assert t.first_trading_day_of_quarter(2027, 1, calendar=cal) == dates[0]
    assert t.last_trading_day_of_quarter(2027, 1, calendar=cal) == date(2027, 3, 31)
    assert t.first_trading_day_of_year(2027, cal) == dates[0]
    assert t.last_trading_day_of_year(2027, cal) == date(2027, 12, 31)
    assert t.remaining_trading_days(D, cal) == len(dates) - 2
    assert (
        t.remaining_trading_days(D, cal, period=span, include_day=True)
        == len(dates) - 1
    )
    index = t.trading_day_index(span.start, span.end, cal)
    assert index.dates == dates and index.ordinal(D) == 2
    assert index.count(span.start, span.end) == len(dates) and index.contains(D)
    with pytest.raises(InvalidOffsetError):
        index.ordinal(D + timedelta(days=5))
    with pytest.raises(ValueError):
        index.contains(span.end)
    with pytest.raises(ValueError):
        index.count(span.start, date(2027, 2, 2))


def test_metadata_and_snapshot_cutoffs():
    cal = calendar()
    result = t.is_trading_day(D, cal, return_result=True, as_of=PUB)
    assert (
        result.value
        and result.calendar_id == cal.calendar_id
        and result.as_of == UTCTimestamp(PUB)
    )
    assert not result.is_projected and not result.trace_truncated
    from commodex.core.calendar.registry import CalendarRegistry

    registry = CalendarRegistry()
    registry.register_calendar(
        cal, calendar_id=cal.calendar_id, version="1", published_at=PUB
    )
    pinned = registry.get_calendar(cal.calendar_id, as_of=PUB)
    assert t.is_trading_day(D, pinned)
    with pytest.raises(ValueError, match="cutoff"):
        t.is_trading_day(D, pinned, as_of=PUB + timedelta(days=1))


def test_provider_failures_are_not_relabelled_as_missing_data():
    class Broken:
        def session_for_date(self, day):
            raise RuntimeError("internal failure")

    with pytest.raises(RuntimeError, match="internal failure"):
        t.is_trading_day(D, Broken(), policy=t.TradingDayPolicy(missing_data="closed"))

    class Invalid:
        def session_for_date(self, day):
            return False

    with pytest.raises(InvalidSessionError):
        t.is_trading_day(D, Invalid())
    with pytest.raises(TypeError, match="session_for_timestamp"):
        t.trade_date_for_timestamp(instant(), Invalid())


@pytest.mark.parametrize(
    "options",
    [
        {"include_pre_open": 1},
        {"allow_projected": 1},
        {"auctions": "guess"},
        {"minimum_duration": timedelta()},
        {"missing_data": "ignore"},
    ],
)
def test_invalid_qualification_policy(options):
    with pytest.raises((TypeError, ValueError)):
        t.TradingDayPolicy(**options)


def test_bounded_search_and_invalid_offsets():
    cal = calendar((template(state=SessionState.MAINTENANCE),))
    with pytest.raises(NoBusinessDayError):
        t.next_trading_day(D, cal, max_search_days=3)
    with pytest.raises(TypeError):
        t.add_trading_days(D, True, calendar())
    with pytest.raises(InvalidOffsetError):
        t.add_trading_days(D, 10**20, calendar())
    with pytest.raises(ValueError):
        t.remaining_trading_days(
            D, calendar(), period=DateRange(date(2027, 2, 1), date(2027, 3, 1))
        )


def test_new_records_roundtrip_with_safe_calendar_serialisation():
    from commodex.core.calendar.serialisation import dumps, loads

    result = t.is_trading_day(D, calendar(), return_result=True)
    assert loads(dumps(result)) == result
