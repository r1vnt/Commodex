"""Unit and integration tests for commodex.instruments.lifecycle.schedules (Section 5)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
import pytest

from commodex.core.calendar.enums import CalendarType
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    HolidayRule,
    SessionTemplate,
    WeekMask,
    YearMonth,
)
from commodex.instruments.lifecycle.enums import CutoffType, LifecycleEventType, LifecycleWindowType
from commodex.instruments.lifecycle.events.recurrence import RecurrenceFrequency, RecurrenceRule
from commodex.instruments.lifecycle.schedules import (
    AnchorValues,
    BatchScheduleRequest,
    DeadlineRule,
    EventAnchorRule,
    LifecycleScheduleBuilder,
    OffsetUnit,
    ScheduleAnchorType,
    WindowRule,
    compare_schedules,
    generate_delivery_schedule,
    generate_event_schedule,
    generate_fixing_schedule,
    generate_lifecycle,
    generate_listing_schedule,
    generate_recurring_schedule,
    generate_schedules_batch,
    generate_settlement_schedule,
    merge_schedules,
    regenerate_affected_events,
    resolve_anchor_date,
    synthetic_cash_future_template,
    synthetic_commodity_swap_template,
    synthetic_option_template,
    synthetic_physical_cargo_template,
    synthetic_physical_future_template,
    validate_schedule,
)


def _cal(cal_id: str = "SYNTH_CAL") -> CalendarDefinition:
    return CalendarDefinition(
        calendar_id=cal_id,
        name="Synthetic Schedule Calendar",
        calendar_type=CalendarType.EXCHANGE,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(HolidayRule(name="Spring Bank Holiday", month=5, day=31),),
        session_templates=(
            SessionTemplate(
                name="reg",
                open_local=time(8, 0),
                close_local=time(17, 0),
                applicable_weekdays=WeekMask.MON_FRI,
            ),
        ),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
        version="1.0.0",
        provenance=CalendarProvenance(source="synthetic-test"),
    )


def test_section_5_1_all_fifteen_event_anchors_delegate_to_core_calendar() -> None:
    cal = _cal("SYNTH_CAL")
    assert len(ScheduleAnchorType) == 15

    # June 2027 contract month: May 31 is a holiday in _cal, so 2 business days before June 1 is May 27 (Thu)
    # Wait: June 1 2027 is Tue; -1 bd skips May 31 (Mon holiday) -> May 28 (Fri); -2 bd -> May 27 (Thu)
    rule_exp = EventAnchorRule(
        rule_id="R.EXP",
        event_type=LifecycleEventType.EXPIRY,
        anchor=ScheduleAnchorType.CONTRACT_MONTH,
        offset=-1,
        offset_unit=OffsetUnit.BUSINESS_DAYS,
        calendar_id="SYNTH_CAL",
    )
    dt, _ = resolve_anchor_date(rule_exp, AnchorValues(contract_month=YearMonth(2027, 6)), calendar=cal)
    assert dt == date(2027, 5, 28)  # May 31 holiday skipped cleanly by Core Calendar!

    # Custom anchor & trade-date anchor
    rule_custom = EventAnchorRule(
        rule_id="R.CUSTOM",
        event_type=LifecycleEventType.INSPECTION if hasattr(LifecycleEventType, "INSPECTION") else LifecycleEventType.QUALITY_RECONCILIATION,
        anchor=ScheduleAnchorType.CUSTOM_EVENT,
        custom_anchor_key="surveyor_nomination",
        offset=3,
        offset_unit=OffsetUnit.BUSINESS_DAYS,
        calendar_id="SYNTH_CAL",
    )
    custom_dt, _ = resolve_anchor_date(
        rule_custom,
        AnchorValues(custom_anchors={"surveyor_nomination": date(2027, 6, 1)}),
        calendar=cal,
    )
    assert custom_dt == date(2027, 6, 4)

    # Physical cargo template exercises loading, B/L, and discharge anchors
    cargo_tpl = synthetic_physical_cargo_template(settlement_calendar_id="SYNTH_CAL")
    cargo_sched = generate_event_schedule(
        cargo_tpl.rules,
        schedule_id="SCHED.CARGO.1",
        lifecycle_id="LC.CARGO.1",
        instrument_id="COMMODEX:CRUDE:CARGO1",
        anchor_values=AnchorValues(
            loading_date=date(2027, 6, 10),
            bill_of_lading_date=date(2027, 6, 12),
            discharge_date=date(2027, 6, 25),
        ),
        calendars={"SYNTH_CAL": cal},
    )
    assert validate_schedule(cargo_sched, require_non_empty=True).is_valid is True
    assert cargo_sched.events_by_type(LifecycleEventType.PROVISIONAL_INVOICE)[0].scheduled_at == date(2027, 6, 17)
    assert cargo_sched.events_by_type(LifecycleEventType.PAYMENT_DUE)[0].scheduled_at == date(2027, 7, 12)


def test_section_5_2_and_5_3_synthetic_future_lifecycle_partial_range_and_conditional_branches() -> None:
    cal = _cal("SYNTH_CAL")
    tpl = synthetic_physical_future_template(trading_calendar_id="SYNTH_CAL")

    # Complete lifecycle generation (matches Section 5.3 multi-milestone structure)
    lc = generate_lifecycle(
        tpl,
        lifecycle_id="LC.SYNTH.CL.2027M06",
        instrument_id="COMMODEX:SYNTH_CL:2027M06",
        anchor_values=AnchorValues(
            listing_date=date(2026, 12, 1),
            contract_month=YearMonth(2027, 6),
        ),
        calendars={"SYNTH_CAL": cal},
        specification_version="1.0.0",
    )
    lc.validate()
    ev_by_type = {e.event_type: e.scheduled_at for e in lc.get_events()}
    assert ev_by_type[LifecycleEventType.FIRST_TRADE] == date(2026, 12, 1)
    assert ev_by_type[LifecycleEventType.DELIVERY_START] == date(2027, 6, 1)
    assert ev_by_type[LifecycleEventType.DELIVERY_END] == date(2027, 6, 30)
    assert ev_by_type[LifecycleEventType.FINAL_INVOICE] == date(2027, 7, 2)
    assert ev_by_type[LifecycleEventType.PAYMENT_DUE] == date(2027, 7, 9)
    assert ev_by_type[LifecycleEventType.FIRST_NOTICE] < ev_by_type[LifecycleEventType.LAST_TRADE]

    # Partial schedule generation over a date range (June 2027 only)
    partial_sched = generate_event_schedule(
        tpl.rules,
        schedule_id="SCHED.PARTIAL.JUN27",
        lifecycle_id="LC.SYNTH.CL.2027M06",
        instrument_id="COMMODEX:SYNTH_CL:2027M06",
        anchor_values=AnchorValues(listing_date=date(2026, 12, 1), contract_month=YearMonth(2027, 6)),
        calendars={"SYNTH_CAL": cal},
        start_date=date(2027, 6, 1),
        end_date=date(2027, 6, 30),
    )
    assert {e.event_type for e in partial_sched.events} == {
        LifecycleEventType.DELIVERY_START,
        LifecycleEventType.DELIVERY_END,
    }

    # Conditional branch & omitted optional events on option template
    opt_tpl = synthetic_option_template(trading_calendar_id="SYNTH_CAL")
    opt_unexercised = generate_event_schedule(
        opt_tpl.rules,
        schedule_id="SCHED.OPT.NOEX",
        lifecycle_id="LC.OPT.1",
        instrument_id="COMMODEX:OPT:2027M06",
        anchor_values=AnchorValues(contract_month=YearMonth(2027, 6)),  # trade_date omitted -> optional premium omitted
        calendars={"SYNTH_CAL": cal},
        conditional_branches=opt_tpl.conditional_branches,
        branch_flags={"exercised_into_futures": False},
    )
    assert not opt_unexercised.events_by_type(LifecycleEventType.PREMIUM_PAYMENT)
    assert not opt_unexercised.events_by_type(LifecycleEventType.ASSIGNMENT)

    opt_exercised = generate_event_schedule(
        opt_tpl.rules,
        schedule_id="SCHED.OPT.EX",
        lifecycle_id="LC.OPT.1",
        instrument_id="COMMODEX:OPT:2027M06",
        anchor_values=AnchorValues(trade_date=date(2027, 1, 4), contract_month=YearMonth(2027, 6)),
        calendars={"SYNTH_CAL": cal},
        conditional_branches=opt_tpl.conditional_branches,
        branch_flags={"exercised_into_futures": True},
    )
    assert len(opt_exercised.events_by_type(LifecycleEventType.PREMIUM_PAYMENT)) == 1
    assert len(opt_exercised.events_by_type(LifecycleEventType.ASSIGNMENT)) == 1
    assert len(opt_exercised.events_by_type(LifecycleEventType.POSITION_CREATION)) == 1


def test_component_generators_merge_compare_amend_windows_deadlines_and_batch() -> None:
    cal = _cal("SYNTH_CAL")
    inst = "COMMODEX:GAS:2027M06"
    lc_id = "LC.GAS.2027M06"

    s_list = generate_listing_schedule(
        schedule_id="S.LIST",
        lifecycle_id=lc_id,
        instrument_id=inst,
        listing_date=date(2026, 12, 1),
        contract_month=YearMonth(2027, 6),
        trading_calendar=cal,
    )
    s_del = generate_delivery_schedule(
        schedule_id="S.DEL",
        lifecycle_id=lc_id,
        instrument_id=inst,
        delivery_start=date(2027, 6, 1),
        delivery_end=date(2027, 6, 30),
        delivery_calendar=cal,
        nomination_offset_business_days=-1,
    )
    s_fix = generate_fixing_schedule(
        schedule_id="S.FIX",
        lifecycle_id=lc_id,
        instrument_id=inst,
        fixing_start=date(2027, 6, 1),
        fixing_end=date(2027, 6, 4),
        fixing_calendar=cal,
    )
    s_set = generate_settlement_schedule(
        schedule_id="S.SET",
        lifecycle_id=lc_id,
        instrument_id=inst,
        anchor_date=date(2027, 6, 30),
        settlement_calendar=cal,
        invoice_offset_business_days=2,
        payment_offset_business_days=5,
    )

    merged = merge_schedules((s_list, s_del, s_fix, s_set), schedule_id="S.MERGED")
    assert validate_schedule(merged, require_non_empty=True).is_valid is True
    assert len(merged.events) == len(s_list.events) + len(s_del.events) + len(s_fix.events) + len(s_set.events)

    # Compare schedules detects differences accurately
    assert compare_schedules(s_set, s_set).is_identical is True
    diff = compare_schedules(s_list, merged)
    assert len(diff.added) == len(merged.events) - len(s_list.events)
    assert diff.removed == ()

    # Targeted amendment regenerates ONLY affected downstream events (invoice -> payment_due), leaving delivery/listing untouched
    tpl = synthetic_physical_future_template(trading_calendar_id="SYNTH_CAL")
    full_sched = generate_event_schedule(
        tpl.rules,
        schedule_id="S.FULL",
        lifecycle_id=lc_id,
        instrument_id=inst,
        anchor_values=AnchorValues(listing_date=date(2026, 12, 1), contract_month=YearMonth(2027, 6)),
        calendars={"SYNTH_CAL": cal},
    )
    inv_ev = full_sched.events_by_type(LifecycleEventType.FINAL_INVOICE)[0]
    amend_res = regenerate_affected_events(
        full_sched,
        amended_event_id=inv_ev.event_id,
        new_scheduled_at=date(2027, 7, 5),
        rules=tpl.rules,
        calendars={"SYNTH_CAL": cal},
        published_at=datetime(2027, 7, 1, 9, 0, tzinfo=UTC),
        recorded_at=datetime(2027, 7, 1, 9, 5, tzinfo=UTC),
        reason="Invoice issuance delayed 1 business day",
    )
    assert len(amend_res.affected_event_ids) == 2  # FINAL_INVOICE + dependent PAYMENT_DUE
    assert len(amend_res.unaffected_event_ids) == len(full_sched.events) - 2
    amended_pay = amend_res.amended_schedule.events_by_type(LifecycleEventType.PAYMENT_DUE)[0]
    assert amended_pay.scheduled_at == date(2027, 7, 12)  # 5 business days after 2027-07-05!

    # Builder + windows + deadlines + recurring schedule
    built = (
        LifecycleScheduleBuilder(schedule_id="S.BUILT", lifecycle_id=lc_id, instrument_id=inst)
        .with_rules(synthetic_commodity_swap_template(fixing_calendar_id="SYNTH_CAL").rules)
        .with_windows(
            (
                WindowRule(
                    window_id="WIN.FIX",
                    window_type=LifecycleWindowType.FIXING,
                    start_event_type=LifecycleEventType.FIRST_FIXING,
                    end_event_type=LifecycleEventType.LAST_FIXING,
                ),
            )
        )
        .with_deadlines(
            (
                DeadlineRule(
                    deadline_id="DL.PAY",
                    event_type=LifecycleEventType.PAYMENT_DUE,
                    cutoff_time=time(16, 0),
                    timezone="UTC",
                    cutoff_type=CutoffType.FIXED_UTC_TIME,
                ),
            )
        )
        .build(anchor_values=AnchorValues(contract_month=YearMonth(2027, 6)), calendars={"SYNTH_CAL": cal})
    )
    assert len(built.windows) == 1 and len(built.deadlines) == 1
    assert built.deadlines[0].is_date_only is False

    rec_sched = generate_recurring_schedule(
        RecurrenceRule("R.DAILY_VM", LifecycleEventType.DAILY_SETTLEMENT, RecurrenceFrequency.BUSINESS_DAILY),
        schedule_id="S.REC",
        lifecycle_id=lc_id,
        instrument_id=inst,
        start_date=date(2027, 6, 1),
        end_date=date(2027, 6, 4),
        calendar=cal,
    )
    assert len(rec_sched.events) == 4

    # Batch schedule generation captures partial failure without aborting valid contracts
    cash_tpl = synthetic_cash_future_template(trading_calendar_id="SYNTH_CAL")
    batch_res = generate_schedules_batch(
        (
            BatchScheduleRequest("B.1", "LC.1", "COMMODEX:CL:2027M06", cash_tpl, AnchorValues(contract_month=YearMonth(2027, 6))),
            BatchScheduleRequest("B.2", "LC.2", "COMMODEX:CL:2027M07", cash_tpl, AnchorValues()),  # missing contract_month -> fails cleanly
        ),
        calendars={"SYNTH_CAL": cal},
    )
    assert len(batch_res.succeeded) == 1 and len(batch_res.failed) == 1
    assert batch_res.all_succeeded is False
