"""Unit tests for commodex.instruments.lifecycle.expiry (Section 9)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
import pytest

from commodex.core.calendar.enums import BusinessDayConvention, CalendarType
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    HolidayRule,
    SessionTemplate,
    WeekMask,
)
from commodex.instruments.lifecycle.enums import LifecycleEventType
from commodex.instruments.lifecycle.expiry import (
    ExpirationOutcomeType,
    ExpirationType,
    ExpirationWindowSpec,
    ExpiryRecord,
    PromptBasis,
    amend_expiry,
    apply_substitute_prompt,
    confirm_maturity,
    confirm_trading_expiry,
    get_expiry,
    get_maturity,
    get_post_expiry_obligations,
    get_prompt_date,
    get_time_to_expiry,
    inspect_trading_vs_contractual_expiry,
    is_expired,
    is_in_expiration_window,
    is_matured,
    process_expiry,
    record_expiry_settlement_election,
    resolve_expiry_outcome,
    resolve_prompt_date,
    validate_expiry_record,
)


def _lme_style_cal() -> CalendarDefinition:
    return CalendarDefinition(
        calendar_id="SYNTH_LME",
        name="Synthetic Metals Prompt Calendar",
        calendar_type=CalendarType.EXCHANGE,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(HolidayRule(name="UK Spring Bank Holiday", month=5, day=31),),
        session_templates=(
            SessionTemplate(
                name="ring",
                open_local=time(11, 40),
                close_local=time(17, 0),
                applicable_weekdays=WeekMask.MON_FRI,
            ),
        ),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
        version="1.0.0",
        provenance=CalendarProvenance(source="synthetic"),
    )


def test_section_9_2_expiration_types_lme_prompt_dates_and_time_to_expiry() -> None:
    assert len(ExpirationType) == 10
    assert len(ExpirationOutcomeType) == 8

    # LME-style daily prompt date with official substitute prompt
    cal = _lme_style_cal()
    prompt_day = resolve_prompt_date(
        date(2027, 5, 31),  # Bank holiday
        calendar=cal,
        business_day_convention=BusinessDayConvention.MODIFIED_FOLLOWING,
    )
    assert prompt_day == date(2027, 5, 28)  # Modified following stays in May!

    cu_rec = ExpiryRecord(
        instrument_id="COMMODEX:CU:PROMPT_20270531",
        expiration_type=ExpirationType.PROMPT_DATE,
        expiry_at=date(2027, 5, 29),
        maturity_at=date(2027, 5, 31),
        prompt_date=date(2027, 5, 31),
        prompt_basis=PromptBasis.DAILY,
        last_trade_at=date(2027, 5, 27),
        calendar_id="SYNTH_LME",
    )
    assert get_expiry(cu_rec) == date(2027, 5, 29)
    assert get_maturity(cu_rec) == date(2027, 5, 31)
    assert get_prompt_date(cu_rec) == date(2027, 5, 31)

    # Substitute prompt preserves original_prompt_date
    cu_sub, sub_ev = apply_substitute_prompt(
        cu_rec,
        substitute_prompt_date=date(2027, 6, 1),
        reason="Official bank holiday prompt substitution",
        source_id="exchange_notice_45",
        published_at=datetime(2027, 5, 1, 8, 0, tzinfo=UTC),
    )
    assert get_prompt_date(cu_sub) == date(2027, 6, 1)
    assert cu_sub.original_prompt_date == date(2027, 5, 31)
    assert sub_ev.event_type is LifecycleEventType.PROMPT_DATE

    # Date-only get_time_to_expiry retains exact date delta and rejects mismatched timestamp precision
    assert get_time_to_expiry(cu_rec, date(2027, 5, 24)) == timedelta(days=5)
    with pytest.raises(TypeError, match="mismatched"):
        get_time_to_expiry(cu_rec, datetime(2027, 5, 24, 12, 0, tzinfo=UTC))

    # Timestamp precision get_time_to_expiry
    opt_rec = ExpiryRecord(
        instrument_id="COMMODEX:CL_OPT:2027M06:K75",
        expiration_type=ExpirationType.OPTION_EXPIRY,
        expiry_at=datetime(2027, 5, 20, 18, 30, tzinfo=UTC),
        last_trade_at=datetime(2027, 5, 20, 18, 30, tzinfo=UTC),
    )
    assert get_time_to_expiry(opt_rec, datetime(2027, 5, 20, 16, 0, tzinfo=UTC)) == timedelta(hours=2, minutes=30)
    assert is_expired(opt_rec, as_of=datetime(2027, 5, 20, 18, 0, tzinfo=UTC)) is False
    assert is_expired(opt_rec, as_of=datetime(2027, 5, 20, 18, 30, tzinfo=UTC)) is True

    # Trading expiry vs contractual maturity & maturity confirmation
    cmp = inspect_trading_vs_contractual_expiry(cu_rec)
    assert cmp.trading_ceases_before_maturity is True
    cu_ltd, _ = confirm_trading_expiry(cu_rec, occurred_at=date(2027, 5, 27), source_id="ex")
    assert is_matured(cu_ltd, as_of=date(2027, 5, 27)) is False
    cu_mat, mat_ev = confirm_maturity(cu_ltd, occurred_at=date(2027, 5, 31), source_id="ex")
    assert is_matured(cu_mat) is True and cu_mat.is_settled is False
    assert mat_ev.event_type is LifecycleEventType.MATURITY


def test_section_9_3_all_eight_outcomes_and_expired_not_settled_or_completed() -> None:
    base = ExpiryRecord(
        instrument_id="COMMODEX:CL:2027M06",
        expiration_type=ExpirationType.SCHEDULED_EXPIRY,
        expiry_at=date(2027, 5, 28),
        maturity_at=date(2027, 6, 30),
    )

    # 1. Option lapses -> NO_FURTHER_OBLIGATION (only case where is_completed becomes True on expiry)
    lapse_res = process_expiry(base, occurred_at=date(2027, 5, 28), source_id="ex", exercised=False)
    assert lapse_res.outcome.outcome_type is ExpirationOutcomeType.NO_FURTHER_OBLIGATION
    assert lapse_res.is_expired is True
    assert lapse_res.is_settled is False
    assert lapse_res.is_completed is True
    assert get_post_expiry_obligations(lapse_res.record) == ()

    # 2. Physical delivery -> EXPIRED, NOT settled, NOT completed, has post-expiry obligation!
    phys_res = process_expiry(
        base,
        occurred_at=date(2027, 5, 28),
        source_id="ex",
        settlement_method="physical",
        obligation_due_at=date(2027, 6, 30),
    )
    assert phys_res.outcome.outcome_type is ExpirationOutcomeType.PHYSICAL_DELIVERY
    assert phys_res.is_expired is True
    assert phys_res.is_settled is False
    assert phys_res.is_completed is False
    assert len(get_post_expiry_obligations(phys_res.record)) == 1
    assert validate_expiry_record(phys_res.record).is_valid is True

    # 3. Cash settlement
    cash_out = resolve_expiry_outcome(base, settlement_method="cash", obligation_due_at=date(2027, 6, 2))
    assert cash_out.outcome_type is ExpirationOutcomeType.CASH_SETTLEMENT

    # 4. Option exercise -> Position creation
    pos_out = resolve_expiry_outcome(base, exercised=True, exercise_creates_position=True)
    assert pos_out.outcome_type is ExpirationOutcomeType.POSITION_CREATION

    # 5. Settlement election
    elec_rec, _ = record_expiry_settlement_election(
        base,
        elected_method="cash",
        permitted_methods=("cash", "physical"),
        elected_at=date(2027, 5, 25),
        source_id="ops",
    )
    elec_out = resolve_expiry_outcome(elec_rec)
    assert elec_out.outcome_type is ExpirationOutcomeType.SETTLEMENT_ELECTION

    # 6. Outstanding fixing
    fix_out = resolve_expiry_outcome(base, fixing_pending=True)
    assert fix_out.outcome_type is ExpirationOutcomeType.OUTSTANDING_FIXING

    # 7. Outstanding payment
    pay_out = resolve_expiry_outcome(base, payment_pending=True, obligation_due_at=date(2027, 7, 9))
    assert pay_out.outcome_type is ExpirationOutcomeType.OUTSTANDING_PAYMENT

    # 8. Multi-leg partial continuation
    cont_res = process_expiry(
        base,
        occurred_at=date(2027, 5, 28),
        source_id="ex",
        surviving_leg_ids=("COMMODEX:CL:2027M07",),
    )
    assert cont_res.outcome.outcome_type is ExpirationOutcomeType.PARTIAL_CONTINUATION
    assert cont_res.is_completed is False
    assert validate_expiry_record(cont_res.record).is_valid is True

    # Expiration window & expiry amendment
    win_spec = ExpirationWindowSpec(
        window_id="WIN.EXP.OPT",
        instrument_id="COMMODEX:CL:2027M06",
        start_at=date(2027, 5, 20),
        end_at=date(2027, 5, 28),
    )
    assert is_in_expiration_window(win_spec, date(2027, 5, 25)) is True
    assert is_in_expiration_window(win_spec, date(2027, 5, 29)) is False

    amended, amend_ev = amend_expiry(
        base,
        new_expiry_at=date(2027, 5, 27),
        reason="Holiday schedule update",
        source_id="exchange_notice_50",
        new_expiration_type=ExpirationType.EARLY_EXPIRY,
    )
    assert amended.expiry_at == date(2027, 5, 27)
    assert amended.expiration_type is ExpirationType.EARLY_EXPIRY
    assert amend_ev.payload["previous_expiry_at"] == "2027-05-28"
