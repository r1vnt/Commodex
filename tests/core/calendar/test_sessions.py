"""Scheduled state/permission, overnight, publication and DST regressions."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from commodex.core.calendar import sessions as s
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.enums import CalendarStatus as Status
from commodex.core.calendar.enums import SessionState as State
from commodex.core.calendar.exceptions import (
    AmbiguousLocalTimeError,
    InvalidSessionError,
    NonexistentLocalTimeError,
    SessionDataUnavailableError,
    SessionNotFoundError,
    SessionOverlapError,
)
from commodex.core.calendar.types import (
    CalendarProvenance,
    DateRange,
    TimeInterval,
    TradeDate,
    UTCTimestamp,
    WeekMask,
)

D = date(2027, 1, 4)  # Synthetic Monday schedule, not an exchange specification.
PUB = datetime(2026, 1, 1, tzinfo=UTC)


def at(hour, *, day=D, minute=0):
    return datetime.combine(day, time(hour, minute), UTC)


def iv(a, b, **kwargs):
    return TimeInterval(UTCTimestamp(at(a, **kwargs)), UTCTimestamp(at(b, **kwargs)))


def provenance(**kwargs):
    values = {
        "source": "Synthetic schedule",
        "source_version": "1",
        "published_at": UTCTimestamp(PUB),
        "status": Status.CONFIRMED,
    }
    values.update(kwargs)
    return CalendarProvenance(**values)


def template(a=9, b=17, **kwargs):
    values = {"name": "synthetic", "open_local": time(a), "close_local": time(b)}
    values.update(kwargs)
    return s.SessionTemplate(**values)


def calendar(templates=None, **kwargs):
    values = {
        "calendar_id": "synthetic",
        "timezone": "UTC",
        "schedules": (
            s.SessionSchedule(
                (template(),) if templates is None else templates,
                provenance=provenance(),
            ),
        ),
    }
    values.update(kwargs)
    return s.SessionCalendar(**values)


def mixed_calendar(**kwargs):
    return calendar(
        (
            template(8, 9, state=State.PRE_OPEN),
            template(9, 10, state=State.AUCTION),
            template(10, 12),
            template(12, 13, state=State.BREAK),
            template(13, 15, segment="tas"),
            template(15, 16, state=State.MAINTENANCE),
            template(16, 17, state=State.AUCTION, execution_allowed=True),
            template(16, 17, is_settlement_window=True),
        ),
        **kwargs,
    )


def test_state_timeline_and_independent_permissions():
    cal = mixed_calendar()
    session = s.get_session(cal, D)
    assert session.calendar_id == "synthetic" and session.trade_date.value == D
    assert session.provenance.source == "Synthetic schedule"
    assert session.status == Status.CONFIRMED
    assert s.is_session_open(cal, at(8)) and not s.is_trading_allowed(cal, at(8))
    assert s.is_order_entry_allowed(cal, at(8)) and s.is_order_cancellation_allowed(
        cal, at(8)
    )
    assert s.is_session_open(cal, at(9)) and not s.is_trading_allowed(cal, at(9))
    assert s.is_trading_allowed(cal, at(10))
    assert not s.is_session_open(cal, at(12)) and not s.is_trading_allowed(cal, at(12))
    assert not s.is_order_entry_allowed(
        cal, at(12)
    ) and not s.is_order_cancellation_allowed(cal, at(12))
    assert not s.is_session_open(cal, at(15))
    assert s.is_trading_allowed(cal, at(16))
    assert not s.is_session_open(cal, at(17))
    assert not s.is_order_entry_allowed(cal, at(17))
    assert not s.is_order_cancellation_allowed(cal, at(17))
    assert s.session_duration(session) == timedelta(hours=5)
    assert s.session_duration(session, permission="order_entry") == timedelta(hours=7)
    assert s.session_duration(session, permission=None) == timedelta(hours=9)
    assert s.session_open(session) == UTCTimestamp(at(8))
    assert s.session_open(session, permission="execution") == UTCTimestamp(at(10))
    assert s.session_close(session) == UTCTimestamp(at(17))
    assert s.get_breaks(session) == (iv(12, 13), iv(15, 16))
    assert s.get_settlement_windows(session) == (iv(16, 17),)
    assert s.get_auction_windows(session) == (iv(9, 10), iv(16, 17))
    assert len(s.get_session_intervals(session, states=[State.AUCTION])) == 2
    assert s.session_gaps(session).intervals == (iv(8, 10), iv(12, 13), iv(15, 16))
    with pytest.raises(FrozenInstanceError):
        session.calendar_id = "other"
    with pytest.raises(ValueError, match="permission"):
        s.get_session_intervals(session, permission="bogus")


def test_interruptions_order_cancel_only_halts_and_remaining_duration():
    override = s.SessionOverride(
        "synthetic", D, interruptions=(iv(11, 12),), provenance=provenance()
    )
    cal = calendar(overrides=[override])
    session = s.get_session(cal, D)
    assert s.get_interruptions(session) == (iv(11, 12),)
    assert s.trade_date_for_timestamp(cal, at(11)) == D
    assert not s.is_trading_allowed(cal, at(11))
    assert not s.is_session_open(cal, at(11))
    assert not s.is_order_cancellation_allowed(cal, at(11))
    assert not s.is_order_entry_allowed(cal, at(11))
    assert s.session_duration(session) == timedelta(hours=7)
    assert s.remaining_trading_duration(session, at(10)) == timedelta(hours=6)
    assert s.remaining_trading_duration(session, at(8)) == timedelta(hours=7)
    assert s.remaining_trading_duration(session, at(18)) == timedelta()
    assert s.next_open(cal, at(10)) == UTCTimestamp(at(12))
    assert s.next_close(cal, at(10)) == UTCTimestamp(at(11))
    cancel_only = calendar(
        (
            template(9, 10),
            template(10, 11, state=State.HALTED, order_cancel_allowed=True),
            template(11, 12),
        )
    )
    assert s.is_order_cancellation_allowed(cancel_only, at(10))
    assert not s.is_session_open(cancel_only, at(10))
    assert not s.is_trading_allowed(cancel_only, at(10))
    assert s.get_interruptions(s.get_session(cancel_only, D)) == (iv(10, 11),)


def test_overnight_and_multi_day_mapping_including_internal_gaps():
    cal = calendar((template(18, 10, open_day_offset=-1), template(11, 17)))
    session = s.get_session(cal, TradeDate(D, "synthetic"))
    assert session.open_time == UTCTimestamp(at(18, day=D - timedelta(days=1)))
    assert s.trade_date_for_timestamp(cal, at(20, day=D - timedelta(days=1))) == D
    assert s.trade_date_for_timestamp(cal, at(10, minute=30)) == D
    assert not s.is_session_open(cal, at(10, minute=30))
    assert s.trade_date_for_timestamp(cal, at(17)) is None
    assert s.session_for_timestamp(cal, at(17, day=D - timedelta(days=1))) is None
    assert s.session_duration(session) == timedelta(hours=22)
    assert cal.session_for_date(D) == session and cal.is_trading_day(D)
    weekly = BusinessDayCalendar(weekmask="Mon")
    multi = calendar(
        (template(9, 17, open_day_offset=-2, close_day_offset=1),),
        business_calendar=weekly,
    )
    assert s.trade_date_for_timestamp(multi, at(12, day=D - timedelta(days=2))) == D
    assert s.session_duration(s.get_session(multi, D)) == timedelta(days=3, hours=8)
    assert s.trading_duration(cal, DateRange(D, D + timedelta(days=1))) == timedelta(
        hours=22
    )


def test_session_overlap_is_not_double_counted_and_ambiguous_labels_rejected():
    first = s.get_session(calendar(), D)
    second = s.get_session(calendar((template(12, 18),)), D)
    assert s.session_overlap(first, second).intervals == (iv(12, 17),)
    assert not s.session_overlap(
        first, s.get_session(calendar(), D + timedelta(days=1))
    ).intervals
    overlapping = calendar((template(9, 18), template(17, 19)))
    with pytest.raises(SessionOverlapError):
        s.get_session(overlapping, D)
    labels = calendar((template(9, 17, close_day_offset=1),))
    with pytest.raises(SessionOverlapError):
        s.get_sessions(labels, D, D + timedelta(days=2))
    with pytest.raises(SessionOverlapError):
        s.session_for_timestamp(labels, at(10, day=D + timedelta(days=1)))


def test_publication_snapshots_historical_templates_and_withdrawal():
    original = s.SessionSchedule((template(9, 17),), provenance=provenance())
    revised = s.SessionSchedule(
        (template(10, 18),),
        provenance=provenance(published_at=UTCTimestamp(PUB + timedelta(days=1))),
        version="2",
    )
    cal = calendar(schedules=(original, revised))
    assert s.session_open(s.get_session(cal, D)) == UTCTimestamp(at(10))
    assert s.session_open(s.get_session(cal, D, as_of=PUB)) == UTCTimestamp(at(9))
    with pytest.raises(SessionDataUnavailableError):
        s.get_session(cal, D, as_of=PUB - timedelta(microseconds=1))
    old = replace(original, effective_to=D)
    modern = replace(revised, effective_from=D)
    assert s.session_open(
        s.get_session(calendar(schedules=[old, modern]), D)
    ) == UTCTimestamp(at(10))
    withdrawn = replace(
        revised, provenance=replace(revised.provenance, status=Status.WITHDRAWN)
    )
    with pytest.raises(SessionDataUnavailableError):
        s.get_session(calendar(schedules=[original, withdrawn]), D)
    conflict = replace(revised, templates=(template(11, 18),))
    with pytest.raises(InvalidSessionError, match="simultaneous"):
        s.get_session(calendar(schedules=[revised, conflict, conflict]), D)
    undated = calendar(schedules=[s.SessionSchedule((template(),))])
    assert s.get_session(undated, D).status == Status.PROJECTED
    with pytest.raises(SessionDataUnavailableError):
        s.get_session(undated, D, as_of=PUB)


def test_overrides_closure_reopening_early_close_late_open_and_scope():
    regular = calendar()
    closure = s.SessionOverride("synthetic", D, closed=True, provenance=provenance())
    closed = replace(regular, overrides=[closure])
    assert s.get_session(closed, D) is None and not closed.is_trading_day(D)
    # The base and closure become visible at the same publication instant.
    withdrawn = replace(closure, provenance=provenance(status=Status.WITHDRAWN))
    assert s.get_session(replace(regular, overrides=[withdrawn]), D) is not None
    empty = s.SessionOverride("synthetic", D, templates=())
    assert s.get_session(replace(regular, overrides=[empty]), D) is None
    weekend = D + timedelta(days=5)
    opening = s.SessionOverride(
        "synthetic", weekend, reopen=True, provenance=provenance()
    )
    assert s.get_session(replace(regular, overrides=[opening]), weekend) is not None
    assert s.get_session(regular, weekend) is None
    adjustment = s.SessionOverride(
        "synthetic", D, open_at=at(10), close_at=at(15), provenance=provenance()
    )
    adjusted = s.get_session(replace(regular, overrides=[adjustment]), D)
    assert adjusted.is_half_day and s.session_duration(adjusted) == timedelta(hours=5)
    assert adjusted.provenance.notes == ("Base schedule 1: Synthetic schedule",)
    projected_base = calendar(
        schedules=[s.SessionSchedule((template(),))], overrides=[adjustment]
    )
    assert s.get_session(projected_base, D).status == Status.PROJECTED
    replacement = replace(adjustment, templates=(template(11, 14),))
    assert s.session_duration(
        s.get_session(calendar(schedules=[], overrides=[replacement]), D)
    ) == timedelta(hours=3)
    clipped = replace(adjustment, close_at=at(8), open_at=at(7))
    assert s.get_session(replace(regular, overrides=[clipped]), D) is None
    with pytest.raises(InvalidSessionError):
        replace(regular, overrides=[replace(closure, calendar_id="other")])
    with pytest.raises(InvalidSessionError):
        s.get_session(regular, TradeDate(D, "other"))
    with pytest.raises(InvalidSessionError, match="simultaneous"):
        s.get_session(
            replace(regular, overrides=[closure, replace(closure, closed=False)]), D
        )


def test_partial_holidays_and_settlement_overlays():
    templates = (
        template(8, 9, state=State.PRE_OPEN),
        template(9, 17),
        template(16, 17, is_settlement_window=True),
    )
    early = s.SessionOverride("synthetic", D, close_at=at(13))
    session = s.get_session(calendar(templates, overrides=[early]), D)
    assert s.session_close(session) == UTCTimestamp(at(13))
    assert not s.get_settlement_windows(session)
    holiday = BusinessDayCalendar(holidays=frozenset({D}))
    assert s.get_session(calendar(business_calendar=holiday), D) is None
    settlement_only = calendar((template(is_settlement_window=True),))
    assert s.get_session(settlement_only, D) is None
    no_monday = calendar((template(applicable_weekdays=WeekMask.from_spec("Tue")),))
    assert s.get_session(no_monday, D) is None


def test_next_previous_sessions_and_permission_boundaries():
    cal = mixed_calendar()
    assert s.next_session(cal, D).trade_date.value == D + timedelta(days=1)
    assert s.previous_session(cal, D).trade_date.value == D - timedelta(days=3)
    assert s.next_session(cal, D, include_start=True).trade_date.value == D
    assert s.previous_session(cal, D, include_start=True).trade_date.value == D
    assert s.next_open(cal, at(8)) == UTCTimestamp(at(10))
    assert s.next_open(
        cal, at(8), permission="order_entry", include_start=True
    ) == UTCTimestamp(at(8))
    assert s.next_open(cal, at(10)) == UTCTimestamp(at(13))
    assert s.next_close(cal, at(12), include_start=True) == UTCTimestamp(at(12))
    assert s.next_close(cal, at(12)) == UTCTimestamp(at(15))
    assert s.next_open(cal, at(18, day=D + timedelta(days=4))) == UTCTimestamp(
        at(10, day=D + timedelta(days=7))
    )
    assert s.next_close(cal, at(18)) == UTCTimestamp(at(12, day=D + timedelta(days=1)))
    closed = calendar(business_calendar=BusinessDayCalendar(weekmask="0000000"))
    for function, argument in (
        (s.next_session, D),
        (s.previous_session, D),
        (s.next_open, at(9)),
        (s.next_close, at(9)),
    ):
        with pytest.raises(SessionNotFoundError):
            function(closed, argument, max_search_days=2)
        with pytest.raises(ValueError):
            function(cal, argument, max_search_days=True)
    bounded = calendar(valid_from=D, valid_to=D)
    with pytest.raises(SessionNotFoundError):
        s.previous_session(bounded, D)
    with pytest.raises(SessionNotFoundError):
        s.next_open(bounded, at(18))
    with pytest.raises(SessionDataUnavailableError):
        s.get_session(bounded, D - timedelta(days=1))


def test_exact_duration_clipping_and_microseconds():
    cal = mixed_calendar()
    assert s.trading_duration(cal, D) == timedelta(hours=5)
    assert s.trading_duration(cal, D, D + timedelta(days=2)) == timedelta(hours=10)
    assert s.trading_duration(cal, at(11), at(14)) == timedelta(hours=2)
    assert s.trading_duration(cal, at(11), at(11)) == timedelta()
    assert s.trading_duration(cal, at(17), at(18)) == timedelta()
    assert s.trading_duration(
        cal, at(11), at(11) + timedelta(microseconds=1)
    ) == timedelta(microseconds=1)
    with pytest.raises(ValueError):
        s.get_sessions(cal, D + timedelta(days=1), D)
    assert not s.get_sessions(cal, DateRange(D, D))
    assert not s.get_sessions(cal, D + timedelta(days=5))
    assert not s.get_sessions(cal, D + timedelta(days=5), D + timedelta(days=7))
    assert (
        s.trading_duration(
            cal, at(0, day=D + timedelta(days=5)), at(0, day=D + timedelta(days=7))
        )
        == timedelta()
    )
    max_day = s.get_sessions(
        calendar(business_calendar=BusinessDayCalendar(weekmask=WeekMask.ALL_DAYS)),
        date.max,
    )
    assert len(max_day) == 1


def test_dst_elapsed_duration_and_explicit_boundary_resolution():
    all_days = BusinessDayCalendar(weekmask=WeekMask.ALL_DAYS)
    cal = calendar(
        (template(0, 4, applicable_weekdays=WeekMask.ALL_DAYS),),
        timezone="Europe/London",
        business_calendar=all_days,
    )
    assert s.session_duration(s.get_session(cal, date(2027, 3, 28))) == timedelta(
        hours=3
    )
    assert s.session_duration(s.get_session(cal, date(2027, 10, 31))) == timedelta(
        hours=5
    )
    gap = replace(
        cal,
        schedules=[
            s.SessionSchedule((template(1, 4, applicable_weekdays=WeekMask.ALL_DAYS),))
        ],
    )
    with pytest.raises(NonexistentLocalTimeError):
        s.get_session(gap, date(2027, 3, 28))
    with pytest.raises(AmbiguousLocalTimeError):
        s.get_session(gap, date(2027, 10, 31))
    assert s.get_session(replace(gap, nonexistent="shift_forward"), date(2027, 3, 28))
    assert s.get_session(replace(gap, ambiguous="later"), date(2027, 10, 31))
    with pytest.raises(ValueError):
        s.is_trading_allowed(cal, datetime(2027, 1, 4, 10))


@pytest.mark.parametrize(
    "factory,error",
    [
        (lambda: s.SessionSchedule([None]), TypeError),
        (
            lambda: s.SessionSchedule([template(open_day_offset=-367)]),
            InvalidSessionError,
        ),
        (lambda: s.SessionSchedule([], effective_from=D, effective_to=D), ValueError),
        (lambda: s.SessionSchedule([], version=""), ValueError),
        (lambda: s.SessionSchedule([], provenance="bad"), TypeError),
        (lambda: s.SessionOverride("", D), ValueError),
        (lambda: s.SessionOverride("synthetic", D, closed=1), TypeError),
        (
            lambda: s.SessionOverride("synthetic", D, open_at=at(12), close_at=at(11)),
            InvalidSessionError,
        ),
        (
            lambda: s.SessionOverride("synthetic", D, interruptions=["bad"]),
            InvalidSessionError,
        ),
        (
            lambda: s.SessionOverride("synthetic", D, closed=True, reopen=True),
            InvalidSessionError,
        ),
        (lambda: calendar(calendar_id=""), ValueError),
        (lambda: calendar(schedules=["bad"]), TypeError),
        (lambda: calendar(overrides=["bad"]), InvalidSessionError),
        (lambda: calendar(valid_from=D, valid_to=D - timedelta(days=1)), ValueError),
        (lambda: calendar(business_calendar="bad"), TypeError),
        (lambda: s.get_session(calendar(), "2027-01-04"), TypeError),
        (lambda: s.SessionInterval(at(9), at(10), execution_allowed=1), TypeError),
        (lambda: template(order_entry_allowed=1), TypeError),
        (lambda: s.TradingSession(D, calendar_id="a", exchange_id="b"), ValueError),
        (lambda: s.TradingSession(D, calendar_id="a", provenance="bad"), TypeError),
        (
            lambda: s.TradingSession(
                D,
                calendar_id="a",
                intervals=[s.SessionInterval(at(9), at(10))],
                interruptions=[iv(8, 9)],
            ),
            InvalidSessionError,
        ),
        (
            lambda: s.TradingSession(
                D,
                calendar_id="a",
                intervals=[s.SessionInterval(at(9), at(10))],
                interruptions=["bad"],
            ),
            InvalidSessionError,
        ),
    ],
)
def test_invalid_inputs(factory, error):
    with pytest.raises(error):
        factory()


def test_no_execution_windows_provide_empty_results():
    session = s.get_session(calendar((template(state=State.PRE_OPEN),)), D)
    assert s.session_open(session, permission="execution") is None
    assert s.session_close(session, permission="execution") is None
    assert s.session_duration(session) == timedelta()
    assert not calendar((template(state=State.PRE_OPEN),)).is_trading_day(D)
    assert not s.get_interruptions(session)
    assert not s.get_breaks(session)
    assert not s.get_auction_windows(session)
    assert s.get_sessions(calendar(schedules=[]), D + timedelta(days=5)) == ()
    with pytest.raises(SessionDataUnavailableError):
        s.get_session(calendar(schedules=[]), D)


def test_timestamp_duration_rejects_ambiguous_assigned_sessions():
    cal = calendar((template(9, 17, close_day_offset=1),))
    with pytest.raises(SessionOverlapError):
        s.trading_duration(cal, at(10), at(12, day=D + timedelta(days=1)))
