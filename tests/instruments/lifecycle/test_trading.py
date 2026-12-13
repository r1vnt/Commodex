"""Unit tests for commodex.instruments.lifecycle.trading (Section 7)."""

from __future__ import annotations

from datetime import UTC, date, datetime
import pytest

from commodex.instruments.lifecycle.enums import LifecycleEventType
from commodex.instruments.lifecycle.trading import (
    HoldingPeriod,
    PositionDateWindow,
    TradingLifecycleRecord,
    TradingLifecycleStatus,
    add_broker_close_out_deadline,
    apply_first_trade,
    apply_holding_period,
    apply_last_trade,
    apply_position_dates,
    can_close_position,
    can_increase_position,
    can_open_position,
    can_reduce_position,
    can_trade,
    close_trading,
    enter_close_only_mode,
    open_trading,
    resume_trading,
    schedule_first_trade_event,
    schedule_last_trade_event,
    suspend_trading,
    terminate_trading,
    validate_trading_lifecycle,
)


def test_trading_permissions_close_only_suspension_and_broker_separation() -> None:
    rec = TradingLifecycleRecord(
        instrument_id="COMMODEX:CL:2027M06",
        calendar_id="SYNTH_EX",
        specification_version="1.0.0",
    )
    # PRE_TRADING: no trading permitted
    assert can_trade(rec) is False
    assert can_open_position(rec) is False

    # Attach official exchange FIRST_TRADE & LAST_TRADE
    rec, ev_ftd_sched = schedule_first_trade_event(rec, first_trade_at=date(2026, 12, 1))
    rec, ev_ltd_sched = schedule_last_trade_event(rec, last_trade_at=date(2027, 5, 28))
    assert ev_ftd_sched.event_type is LifecycleEventType.FIRST_TRADE
    assert ev_ltd_sched.event_type is LifecycleEventType.LAST_TRADE

    # Confirm FIRST_TRADE -> OPEN: all 5 permissions True
    ftd_res = apply_first_trade(rec, occurred_at=date(2026, 12, 1), source_id="exchange_feed")
    rec = ftd_res.record
    assert rec.status is TradingLifecycleStatus.OPEN
    assert can_open_position(rec, as_of=date(2027, 1, 15)) is True
    assert can_increase_position(rec, as_of=date(2027, 1, 15)) is True
    assert can_reduce_position(rec, as_of=date(2027, 1, 15)) is True
    assert can_close_position(rec, as_of=date(2027, 1, 15)) is True
    assert can_trade(rec, as_of=date(2027, 1, 15)) is True

    # Broker-specific close-out deadline (May 21) is distinct from official exchange LTD (May 28)!
    rec = add_broker_close_out_deadline(
        rec,
        broker_id="RETAIL_BROKER_A",
        enforces_close_only_from=date(2027, 5, 18),
        deadline_at=date(2027, 5, 21),
    )
    assert rec.last_trade_at == date(2027, 5, 28)  # official exchange LTD untouched!
    # On May 19: broker enforces close-only, while exchange remains fully OPEN
    assert can_open_position(rec, as_of=date(2027, 5, 19)) is True
    assert can_open_position(rec, as_of=date(2027, 5, 19), broker_id="RETAIL_BROKER_A") is False
    assert can_increase_position(rec, as_of=date(2027, 5, 19), broker_id="RETAIL_BROKER_A") is False
    assert can_reduce_position(rec, as_of=date(2027, 5, 19), broker_id="RETAIL_BROKER_A") is True
    assert can_close_position(rec, as_of=date(2027, 5, 19), broker_id="RETAIL_BROKER_A") is True
    # On May 24: broker deadline passed -> closed for broker, still open on exchange!
    assert can_trade(rec, as_of=date(2027, 5, 24), broker_id="RETAIL_BROKER_A") is False
    assert can_trade(rec, as_of=date(2027, 5, 24)) is True

    # Exchange CLOSE_ONLY mode
    co_res = enter_close_only_mode(
        rec,
        effective_at=date(2027, 5, 25),
        reason="Pre-expiry risk reduction",
        source_id="exchange_ops",
    )
    rec_co = co_res.record
    assert can_open_position(rec_co, as_of=date(2027, 5, 26)) is False
    assert can_increase_position(rec_co, as_of=date(2027, 5, 26)) is False
    assert can_reduce_position(rec_co, as_of=date(2027, 5, 26)) is True
    assert can_close_position(rec_co, as_of=date(2027, 5, 26)) is True
    assert can_trade(rec_co, as_of=date(2027, 5, 26)) is True

    # Suspension -> Resumption -> Session close -> Reopen
    susp = suspend_trading(rec_co, suspended_at=datetime(2027, 5, 26, 11, 0, tzinfo=UTC), reason="Halt", source_id="ex")
    assert can_trade(susp.record) is False
    resumed = resume_trading(susp.record, resumed_at=datetime(2027, 5, 26, 12, 0, tzinfo=UTC), source_id="ex", resume_as_close_only=True)
    assert resumed.record.status is TradingLifecycleStatus.CLOSE_ONLY
    closed = close_trading(resumed.record, closed_at=datetime(2027, 5, 26, 17, 0, tzinfo=UTC), source_id="ex")
    assert can_trade(closed.record) is False
    reopened = open_trading(closed.record, opened_at=datetime(2027, 5, 27, 8, 0, tzinfo=UTC), source_id="ex")
    assert reopened.record.status is TradingLifecycleStatus.OPEN


def test_holding_periods_position_dates_termination_with_obligations_and_validation() -> None:
    rec = TradingLifecycleRecord(
        instrument_id="COMMODEX:CL:2027M06",
        status=TradingLifecycleStatus.OPEN,
        first_trade_at=date(2026, 12, 1),
        last_trade_at=date(2027, 5, 28),
    )
    # Holding period & position dates tracked independently (CME-style calendar)
    hp = HoldingPeriod(first_holding=date(2027, 5, 25), last_holding=date(2027, 6, 30))
    assert hp.contains(date(2027, 6, 1)) is True
    rec, (ev_fh, ev_lh) = apply_holding_period(rec, hp)
    assert ev_fh.event_type is LifecycleEventType.FIRST_HOLDING
    assert ev_lh.event_type is LifecycleEventType.LAST_HOLDING

    pw = PositionDateWindow(first_position=date(2027, 5, 24), last_position=date(2027, 6, 29))
    assert pw.contains(date(2027, 5, 24)) is True
    rec, (ev_fp, ev_lp) = apply_position_dates(rec, pw)
    assert ev_fp.event_type is LifecycleEventType.FIRST_POSITION
    assert ev_lp.event_type is LifecycleEventType.LAST_POSITION

    assert validate_trading_lifecycle(rec).is_valid is True

    # Trading termination preserves outstanding physical delivery / settlement obligations
    term = apply_last_trade(
        rec,
        occurred_at=datetime(2027, 5, 28, 18, 30, tzinfo=UTC),
        source_id="exchange_feed",
        has_outstanding_obligations=True,
    )
    assert term.record.status is TradingLifecycleStatus.TERMINATED
    assert term.record.has_outstanding_obligations is True
    assert can_trade(term.record) is False
    assert validate_trading_lifecycle(term.record).is_valid is True

    # Permanent termination helper also preserves obligations & blocks reopening
    term2 = terminate_trading(
        rec,
        terminated_at=datetime(2027, 5, 28, 18, 30, tzinfo=UTC),
        source_id="exchange_feed",
        has_outstanding_obligations=True,
    )
    assert term2.event.payload["trading_event"] == "TRADING_TERMINATION"
    with pytest.raises(ValueError):
        open_trading(term2.record, opened_at=datetime(2027, 5, 29, 8, 0, tzinfo=UTC), source_id="ex")

    # Validation catches invalid broker deadline after exchange LTD
    bad = add_broker_close_out_deadline(rec, broker_id="BAD_BROKER", deadline_at=date(2027, 6, 5))
    val = validate_trading_lifecycle(bad)
    assert any(i.code == "LC_TRADE_BROKER_AFTER_EXCHANGE_LTD" for i in val.issues)
