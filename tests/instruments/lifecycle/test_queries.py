"""Tests for Section 23 — Lifecycle queries (commodex.instruments.lifecycle.queries)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.core.conventions.contract import (
    american_exercise,
    cash_exercise_outcome,
)
from commodex.core.conventions.settlement.types import SettlementPeriod
from commodex.instruments.lifecycle.base import InstrumentLifecycle
from commodex.instruments.lifecycle.delivery import (
    DeliveryLifecycleStatus,
    DeliveryObligationState,
    DeliveryRecord,
    DeliveryWindowSpec,
    record_partial_delivery,
)
from commodex.instruments.lifecycle.enums import (
    LifecycleEventCategory,
    LifecycleEventStatus,
    LifecycleEventType,
)
from commodex.instruments.lifecycle.exercise import (
    ExerciseState,
    ExerciseWindowSpec,
    OptionRight,
)
from commodex.instruments.lifecycle.fixing import (
    FixingState,
    PricingWindowSpec,
    create_scheduled_fixings,
    record_fixing,
)
from commodex.instruments.lifecycle.nominations import NominationWindowSpec
from commodex.instruments.lifecycle.notices import (
    NoticeWindowSpec,
    create_delivery_notice,
)
from commodex.instruments.lifecycle.queries import (
    EventFilterCriteria,
    batch_date_matrix,
    batch_missed_deadlines,
    batch_query,
    batch_upcoming_deadlines,
    batch_upcoming_events,
    filter_events,
    get_all_events,
    get_cash_settlement_date,
    get_completion_date,
    get_earliest_event,
    get_event_by_id,
    get_event_date_info,
    get_event_status_counts,
    get_events_by_category,
    get_events_by_status,
    get_events_by_type,
    get_events_in_range,
    get_expiry_date,
    get_final_settlement_date,
    get_first_delivery_date,
    get_first_fixing_date,
    get_first_holding_date,
    get_first_notice_date,
    get_first_position_date,
    get_first_trade_date,
    get_last_delivery_date,
    get_last_fixing_date,
    get_last_holding_date,
    get_last_notice_date,
    get_last_position_date,
    get_last_trade_date,
    get_latest_event,
    get_lifecycle_status,
    get_listing_date,
    get_maturity_date,
    get_missed_deadlines,
    get_next_event,
    get_outstanding_cash_obligations,
    get_outstanding_notices,
    get_outstanding_obligations,
    get_outstanding_physical_obligations,
    get_overdue_obligations,
    get_payment_due_date,
    get_prompt_date,
    get_remaining_delivery_days,
    get_remaining_delivery_hours,
    get_remaining_exercise_windows,
    get_remaining_exposure,
    get_remaining_fixings,
    get_remaining_gas_days,
    get_remaining_notional_inputs,
    get_remaining_payments,
    get_remaining_quantity,
    get_time_to_delivery,
    get_time_to_expiry,
    get_time_to_first_notice,
    get_time_to_last_trade,
    get_time_to_settlement,
    get_upcoming_deadlines,
    get_upcoming_events,
    group_events_by_category,
    group_events_by_status,
    group_events_by_type,
    is_instrument_active,
    is_instrument_complete,
    is_instrument_terminated,
    query_instrument_eligibility,
    summarize_outstanding_obligations,
)
from commodex.instruments.lifecycle.settlement import (
    CashObligation,
    PhysicalObligation,
    SettlementDateSchedule,
    SettlementMethod,
    SettlementState,
    record_hybrid_settlement,
)
from commodex.instruments.lifecycle.trading import (
    TradingLifecycleRecord,
    TradingLifecycleStatus,
)
from commodex.instruments.lifecycle.types import (
    LifecycleDeadline,
    LifecycleEvent,
    LifecycleSchedule,
)


def _build_full_lifecycle(instrument_id: str = "SYNTH.FUT.CRUDE.202706") -> InstrumentLifecycle:
    spec_dates = [
        ("EV.LIST", LifecycleEventType.LISTING, date(2026, 11, 20), LifecycleEventStatus.COMPLETED),
        ("EV.FTD", LifecycleEventType.FIRST_TRADE, date(2026, 12, 1), LifecycleEventStatus.COMPLETED),
        ("EV.FHD", LifecycleEventType.FIRST_HOLDING, date(2027, 5, 18), LifecycleEventStatus.SCHEDULED),
        ("EV.FPD", LifecycleEventType.FIRST_POSITION, date(2027, 5, 20), LifecycleEventStatus.SCHEDULED),
        ("EV.FND", LifecycleEventType.FIRST_NOTICE, date(2027, 5, 25), LifecycleEventStatus.SCHEDULED),
        ("EV.LHD", LifecycleEventType.LAST_HOLDING, date(2027, 5, 27), LifecycleEventStatus.SCHEDULED),
        ("EV.LTD", LifecycleEventType.LAST_TRADE, date(2027, 5, 28), LifecycleEventStatus.SCHEDULED),
        ("EV.EXP", LifecycleEventType.EXPIRY, date(2027, 5, 28), LifecycleEventStatus.SCHEDULED),
        ("EV.MAT", LifecycleEventType.MATURITY, date(2027, 5, 28), LifecycleEventStatus.SCHEDULED),
        ("EV.PRM", LifecycleEventType.PROMPT_DATE, date(2027, 5, 31), LifecycleEventStatus.SCHEDULED),
        ("EV.LPD", LifecycleEventType.LAST_POSITION, date(2027, 5, 31), LifecycleEventStatus.SCHEDULED),
        ("EV.LND", LifecycleEventType.LAST_NOTICE, date(2027, 5, 31), LifecycleEventStatus.SCHEDULED),
        ("EV.FDD", LifecycleEventType.FIRST_DELIVERY, date(2027, 6, 1), LifecycleEventStatus.SCHEDULED),
        ("EV.FFX", LifecycleEventType.FIRST_FIXING, date(2027, 6, 1), LifecycleEventStatus.SCHEDULED),
        ("EV.LFX", LifecycleEventType.LAST_FIXING, date(2027, 6, 28), LifecycleEventStatus.SCHEDULED),
        ("EV.LDD", LifecycleEventType.LAST_DELIVERY, date(2027, 6, 30), LifecycleEventStatus.SCHEDULED),
        ("EV.FSD", LifecycleEventType.FINAL_SETTLEMENT, date(2027, 7, 2), LifecycleEventStatus.SCHEDULED),
        ("EV.CSD", LifecycleEventType.CASH_SETTLEMENT, date(2027, 7, 3), LifecycleEventStatus.SCHEDULED),
        ("EV.PAY", LifecycleEventType.PAYMENT_DUE, date(2027, 7, 5), LifecycleEventStatus.DUE),
        ("EV.CMP", LifecycleEventType.COMPLETION, date(2027, 7, 6), LifecycleEventStatus.SCHEDULED),
    ]
    events = []
    for eid, etype, dt, st in spec_dates:
        dl = (
            LifecycleDeadline(deadline_id=f"DL:{eid}", deadline_at=dt)
            if etype in {LifecycleEventType.FIRST_NOTICE, LifecycleEventType.LAST_TRADE, LifecycleEventType.PAYMENT_DUE}
            else None
        )
        events.append(
            LifecycleEvent(
                event_id=f"{instrument_id}:{eid}",
                instrument_id=instrument_id,
                event_type=etype,
                status=st,
                scheduled_at=dt,
                occurred_at=dt if st is LifecycleEventStatus.COMPLETED else None,
                deadline=dl,
            )
        )
    return InstrumentLifecycle(
        lifecycle_id=f"LC:{instrument_id}",
        instrument_id=instrument_id,
        events=tuple(events),
    )


def test_section_23_1_all_twenty_date_queries_and_event_filtering() -> None:
    """Verify all 20 required date queries plus event retrieval, status, and filtering."""
    lc = _build_full_lifecycle()

    assert get_listing_date(lc) == date(2026, 11, 20)
    assert get_first_trade_date(lc) == date(2026, 12, 1)
    assert get_last_trade_date(lc) == date(2027, 5, 28)
    assert get_first_notice_date(lc) == date(2027, 5, 25)
    assert get_last_notice_date(lc) == date(2027, 5, 31)
    assert get_first_position_date(lc) == date(2027, 5, 20)
    assert get_last_position_date(lc) == date(2027, 5, 31)
    assert get_first_holding_date(lc) == date(2027, 5, 18)
    assert get_last_holding_date(lc) == date(2027, 5, 27)
    assert get_expiry_date(lc) == date(2027, 5, 28)
    assert get_maturity_date(lc) == date(2027, 5, 28)
    assert get_prompt_date(lc) == date(2027, 5, 31)
    assert get_first_delivery_date(lc) == date(2027, 6, 1)
    assert get_last_delivery_date(lc) == date(2027, 6, 30)
    assert get_first_fixing_date(lc) == date(2027, 6, 1)
    assert get_last_fixing_date(lc) == date(2027, 6, 28)
    assert get_final_settlement_date(lc) == date(2027, 7, 2)
    assert get_cash_settlement_date(lc) == date(2027, 7, 3)
    assert get_payment_due_date(lc) == date(2027, 7, 5)
    assert get_completion_date(lc) == date(2027, 7, 6)

    info = get_event_date_info(lc, LifecycleEventType.FIRST_TRADE)
    assert info.status is LifecycleEventStatus.COMPLETED
    assert len(get_all_events(lc)) == 20
    assert get_event_by_id(lc, "SYNTH.FUT.CRUDE.202706:EV.EXP") is not None
    assert len(get_events_by_type(lc, LifecycleEventType.EXPIRY)) == 1
    assert len(get_events_by_category(lc, LifecycleEventCategory.DELIVERY)) == 2
    assert len(get_events_by_status(lc, LifecycleEventStatus.COMPLETED)) == 2
    assert get_earliest_event(lc).event_type is LifecycleEventType.LISTING  # type: ignore[union-attr]
    assert get_latest_event(lc).event_type is LifecycleEventType.COMPLETION  # type: ignore[union-attr]
    assert len(get_events_in_range(lc, date(2027, 6, 1), date(2027, 6, 30))) == 4

    # Status & filtering/grouping
    st = get_lifecycle_status(lc, as_of=date(2027, 5, 1))
    assert st.total_events == 20 and st.completed_events == 2
    assert is_instrument_active(lc) is True
    assert is_instrument_complete(lc) is False
    assert is_instrument_terminated(lc) is False
    assert get_event_status_counts(lc)[LifecycleEventStatus.COMPLETED] == 2

    filtered = filter_events(
        lc,
        EventFilterCriteria(
            categories=(LifecycleEventCategory.NOTICES, LifecycleEventCategory.EXPIRY),
            only_active=True,
        ),
    )
    assert len(filtered) == 5
    assert LifecycleEventType.EXPIRY in group_events_by_type(lc)
    assert LifecycleEventCategory.SETTLEMENT in group_events_by_category(lc)
    assert LifecycleEventStatus.DUE in group_events_by_status(lc)


def test_section_23_2_deadlines_and_time_to_milestones_with_core_calendar_and_daycount() -> None:
    """Verify all 9 deadline/time-to-milestone queries with Core Calendar & DayCount delegation."""
    lc = _build_full_lifecycle()
    cal = BusinessDayCalendar()
    as_of = date(2027, 5, 18)

    nxt = get_next_event(lc, as_of=as_of)
    assert nxt is not None and nxt.event_type is LifecycleEventType.FIRST_HOLDING

    upcoming_7d = get_upcoming_events(lc, as_of=as_of, horizon=timedelta(days=7))
    assert [e.event_type for e in upcoming_7d] == [
        LifecycleEventType.FIRST_HOLDING,
        LifecycleEventType.FIRST_POSITION,
        LifecycleEventType.FIRST_NOTICE,
    ]

    # Deadlines: at 2027-05-26, FIRST_NOTICE (May 25) is missed while LAST_TRADE (May 28) is upcoming
    missed = get_missed_deadlines(lc, as_of=date(2027, 5, 26))
    assert [d.event_type for d in missed] == [LifecycleEventType.FIRST_NOTICE.value]
    assert missed[0].is_missed is True

    up_dl = get_upcoming_deadlines(lc, as_of=date(2027, 5, 26))
    assert [d.event_type for d in up_dl] == [
        LifecycleEventType.LAST_TRADE.value,
        LifecycleEventType.LAST_NOTICE.value,
        LifecycleEventType.PAYMENT_DUE.value,
    ]

    # Time-to-milestone queries with Core Calendar business days & Core DayCount ACT/365F
    tte = get_time_to_expiry(
        lc, as_of=as_of, calendar=cal, day_count_convention="ACT/365F"
    )
    assert tte.calendar_days == 10
    assert tte.business_days == 8  # May 19,20,21,24,25,26,27,28
    assert tte.year_fraction == Decimal("10") / Decimal("365")
    assert tte.event_status is LifecycleEventStatus.SCHEDULED
    assert tte.counting_convention == "ACT/365F"

    assert get_time_to_last_trade(lc, as_of=as_of).calendar_days == 10
    assert get_time_to_first_notice(lc, as_of=as_of).calendar_days == 7
    assert get_time_to_delivery(lc, as_of=as_of).calendar_days == 14
    assert get_time_to_settlement(lc, as_of=as_of).calendar_days == 45


def test_section_23_3_remaining_exposure_obligations_eligibility_and_batch() -> None:
    """Verify all 10 remaining exposure queries, DST power hours, Units conversion, obligations, eligibility, and batch."""
    # DST spring-forward electricity delivery period (half-open [2027-03-27, 2027-03-30) -> Mar 27, 28 (23h), 29)
    # Starting as_of 2027-03-28 (DST spring-forward day + March 29) -> 23 + 24 = 47h, 2 delivery days!
    power_period = DeliveryPeriod(
        interval=DateRange(date(2027, 3, 27), date(2027, 3, 30)),
        timezone="Europe/London",
        commodity="POWER",
    )
    assert get_remaining_delivery_days(power_period, as_of=date(2027, 3, 28)) == 2
    assert get_remaining_delivery_hours(power_period, as_of=date(2027, 3, 28)) == Decimal("47")

    gas_period = DeliveryPeriod(
        interval=DateRange(date(2027, 6, 1), date(2027, 6, 11)),
        timezone="Europe/Amsterdam",
        commodity="GAS",
    )
    assert get_remaining_gas_days(gas_period, as_of=date(2027, 6, 6)) == 5

    # Physical delivery remaining quantity + Core Units conversion (17,500 tonnes -> 17,500,000 kg)
    del_state = DeliveryObligationState(
        obligation_id="OB.COAL.1",
        instrument_id="SYNTH.COAL.PHYS",
        contracted_quantity=Decimal("50000"),
        quantity_unit="tonne",
    )
    del_state = record_partial_delivery(
        del_state,
        DeliveryRecord(
            delivery_id="DEL.1",
            instrument_id="SYNTH.COAL.PHYS",
            quantity=Decimal("32500"),
            quantity_unit="tonne",
            accepted_quantity=Decimal("32500"),
            delivered_at=date(2027, 6, 5),
            delivery_location="ROTTERDAM",
            status=DeliveryLifecycleStatus.ACCEPTED,
            source_id="terminal",
        ),
    ).state
    assert get_remaining_quantity(del_state) == Decimal("17500")
    assert get_remaining_quantity(del_state, target_unit="kg") == Decimal("17500000")

    # Remaining notional inputs
    notional = get_remaining_notional_inputs(
        remaining_quantity=Decimal("17500"),
        quantity_unit="tonne",
        reference_price=Decimal("120"),
        price_unit="USD/tonne",
        currency="USD",
    )
    assert notional.indicative_notional == Decimal("2100000")

    # Remaining fixings (5 scheduled, 2 received & accepted -> 3 remaining)
    fix_dates = [date(2027, 6, d) for d in range(1, 6)]
    fix_state = FixingState(
        instrument_id="SYNTH.COAL.PHYS",
        benchmark_id="BENCH.COAL",
        scheduled_fixings=create_scheduled_fixings("SYNTH.COAL.PHYS", "BENCH.COAL", fix_dates),
    )
    for idx in range(2):
        fix_state = record_fixing(
            fix_state,
            observation_id=f"OBS.{idx}",
            fixing_date=fix_dates[idx],
            price=Decimal("120"),
            received_at=fix_dates[idx],
            source_id="pra",
            auto_accept=True,
        ).state
    assert len(get_remaining_fixings(fix_state)) == 3

    # Consolidated exposure snapshot
    lc1 = _build_full_lifecycle("SYNTH.FUT.1")
    snap = get_remaining_exposure(
        instrument_id="SYNTH.COAL.PHYS",
        as_of=date(2027, 6, 6),
        delivery_period=gas_period,
        is_gas=True,
        delivery_state=del_state,
        fixing_state=fix_state,
        lifecycle=lc1,
        reference_price=Decimal("120"),
        currency="USD",
    )
    assert snap.remaining_gas_days == 5
    assert snap.remaining_quantity == Decimal("17500")
    assert snap.remaining_fixings_count == 3
    assert snap.remaining_payments_count == 1
    assert snap.notional_inputs is not None
    assert snap.notional_inputs.indicative_notional == Decimal("2100000")
    assert len(get_remaining_payments(lc1, as_of=date(2027, 6, 6))) == 1

    # Remaining exercise windows & outstanding notices
    ew1 = ExerciseWindowSpec(
        window_id="EW.PAST",
        instrument_id="SYNTH.OPT.1",
        start_at=date(2027, 4, 1),
        end_at=date(2027, 4, 30),
    )
    ew2 = ExerciseWindowSpec(
        window_id="EW.OPEN",
        instrument_id="SYNTH.OPT.1",
        start_at=date(2027, 6, 1),
        end_at=date(2027, 6, 30),
    )
    assert get_remaining_exercise_windows((ew1, ew2), as_of=date(2027, 6, 6)) == (ew2,)

    not1 = create_delivery_notice(
        notice_id="NOT.1",
        instrument_id="SYNTH.COAL.PHYS",
        issuer_id="SELLER",
        notice_at=date(2027, 5, 25),
        quantity=Decimal("10000"),
        quantity_unit="tonne",
        delivery_location="ROTTERDAM",
    )
    assert len(get_outstanding_notices((not1,))) == 1

    # Outstanding obligations (cash, physical, overdue)
    sett_state = SettlementState(instrument_id="SYNTH.COAL.PHYS", default_method=SettlementMethod.HYBRID)
    sett_state = record_hybrid_settlement(
        sett_state,
        record_id="REC.HYB.1",
        dates=SettlementDateSchedule(settlement_due_date=date(2027, 6, 1)),
        cash_obligations=(
            CashObligation(
                obligation_id="OB.C1",
                contract_id="SYNTH.COAL.PHYS",
                payer_id="BUYER",
                receiver_id="SELLER",
                due_date=date(2027, 6, 1),
                convention_id="SETT.CASH",
                reference_version="1.0.0",
                amount=Decimal("2100000"),
                currency="USD",
            ),
        ),
        physical_obligations=(
            PhysicalObligation(
                obligation_id="OB.P1",
                contract_id="SYNTH.COAL.PHYS",
                payer_id="SELLER",
                receiver_id="BUYER",
                due_date=date(2027, 6, 10),
                convention_id="SETT.PHYS",
                reference_version="1.0.0",
                quantity=Decimal("17500"),
                quantity_unit="tonne",
                commodity_id="COAL",
                delivery_location="ROTTERDAM",
                delivery_period=SettlementPeriod(date(2027, 6, 1), date(2027, 6, 30)),
            ),
        ),
        source_id="ops",
    ).state
    assert len(get_outstanding_obligations(sett_state)) == 2
    assert len(get_outstanding_cash_obligations(sett_state, currency="USD")) == 1
    assert len(get_outstanding_physical_obligations(sett_state, commodity_id="COAL")) == 1
    assert len(get_overdue_obligations(sett_state, as_of=date(2027, 6, 5))) == 1
    summary = summarize_outstanding_obligations(sett_state, as_of=date(2027, 6, 5))
    assert summary.total_outstanding_count == 2 and len(summary.overdue_obligations) == 1

    # Consolidated eligibility snapshot across domains
    elig = query_instrument_eligibility(
        instrument_id="SYNTH.OPT.1",
        as_of=date(2027, 6, 6),
        trading_record=TradingLifecycleRecord(
            instrument_id="SYNTH.OPT.1",
            status=TradingLifecycleStatus.OPEN,
            first_trade_at=date(2027, 1, 1),
            last_trade_at=date(2027, 6, 20),
        ),
        notice_window=NoticeWindowSpec(
            window_id="NW.1",
            instrument_id="SYNTH.OPT.1",
            start_at=date(2027, 6, 1),
            end_at=date(2027, 6, 10),
        ),
        nomination_window=NominationWindowSpec(
            window_id="NOMW.1",
            instrument_id="SYNTH.OPT.1",
            start_at=date(2027, 6, 1),
            end_at=date(2027, 6, 10),
        ),
        exercise_state=ExerciseState(
            instrument_id="SYNTH.OPT.1",
            option_right=OptionRight.CALL,
            strike_price=Decimal("80"),
            total_quantity=Decimal("10"),
            style_convention=american_exercise(start_date=date(2027, 6, 1), end_date=date(2027, 6, 30)),
            outcome_convention=cash_exercise_outcome(settlement_currency="USD"),
        ),
        delivery_window=DeliveryWindowSpec(
            window_id="DW.1",
            instrument_id="SYNTH.OPT.1",
            start_at=date(2027, 6, 1),
            end_at=date(2027, 6, 30),
        ),
        pricing_window=PricingWindowSpec(
            window_id="PW.1",
            instrument_id="SYNTH.OPT.1",
            benchmark_id="BENCH.1",
            start_date=date(2027, 6, 1),
            end_date=date(2027, 6, 30),
        ),
    )
    assert elig.can_trade is True
    assert elig.can_open_position is True
    assert elig.can_submit_notice is True
    assert elig.can_nominate is True
    assert elig.can_exercise is True
    assert elig.within_delivery_window is True
    assert elig.within_pricing_window is True

    # Batch portfolio queries
    lc2 = _build_full_lifecycle("SYNTH.FUT.2")
    bq = batch_query((lc1, lc2), get_expiry_date)
    assert all(r.ok and r.value == date(2027, 5, 28) for r in bq)
    assert len(batch_upcoming_events((lc1, lc2), as_of=date(2027, 5, 25), horizon=timedelta(days=5))) > 0
    assert len(batch_upcoming_deadlines((lc1, lc2), as_of=date(2027, 5, 20))) == 8
    assert len(batch_missed_deadlines((lc1, lc2), as_of=date(2027, 5, 26))) == 2
    matrix = batch_date_matrix((lc1, lc2))
    assert matrix["SYNTH.FUT.1"]["expiry"] == date(2027, 5, 28)
    assert matrix["SYNTH.FUT.2"]["final_settlement"] == date(2027, 7, 2)
