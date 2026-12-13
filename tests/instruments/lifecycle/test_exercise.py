"""Tests for Section 13 — Exercise and assignment lifecycle (commodex.instruments.lifecycle.exercise)."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.core.conventions.contract import (
    american_exercise,
    bermudan_exercise,
    cash_exercise_outcome,
    european_exercise,
    futures_exercise_outcome,
    physical_exercise_outcome,
)
from commodex.instruments.lifecycle.enums import LifecycleEventType
from commodex.instruments.lifecycle.exercise import (
    AssignmentMethod,
    ConditionalExerciseCriteria,
    ExerciseMethod,
    ExerciseOutcomeType,
    ExerciseState,
    ExerciseStyle,
    ExerciseStyleConvention,
    ExerciseWindowSpec,
    OptionLifecycleStatus,
    OptionRight,
    PositionDirection,
    allocate_pro_rata_assignment,
    can_exercise_american,
    can_exercise_bermudan,
    can_exercise_european,
    check_exercise_eligibility,
    evaluate_automatic_exercise,
    exercise_american,
    exercise_bermudan,
    exercise_european,
    get_bermudan_exercise_dates,
    get_exercise_deadline,
    get_exercise_window,
    is_exercise_eligible,
    is_exercise_window_open,
    open_exercise_window,
    process_automatic_exercise,
    process_conditional_exercise,
    process_manual_exercise,
    process_partial_exercise,
    record_assignment,
    record_lapse,
    submit_exercise_notice,
    validate_exercise_state,
)


def test_european_automatic_cash_settled_itm_otm_and_contrary_abandonment() -> None:
    """Exercise European cash-settled option via contractual automatic threshold, lapse, and abandonment."""
    expiry = date(2027, 6, 18)
    style_conv = european_exercise(
        method=ExerciseMethod.AUTOMATIC,
        expiry_date=expiry,
        cutoff_time=time(17, 0),
        timezone="UTC",
        automatic_exercise_threshold=Decimal("0.01"),
        allows_abandonment=True,
    )
    out_conv = cash_exercise_outcome(
        settlement_currency="USD",
        settlement_convention_id="SETT.CASH.CRUDE",
    )

    state = ExerciseState(
        instrument_id="SYNTH.CRUDE.CALL.80.202706",
        option_right=OptionRight.CALL,
        strike_price=Decimal("80"),
        total_quantity=Decimal("100"),
        quantity_unit="contracts",
        style_convention=style_conv,
        outcome_convention=out_conv,
    )

    # Not eligible before maturity date or after cutoff time
    assert not can_exercise_european(state, date(2027, 6, 17))
    assert can_exercise_european(state, date(2027, 6, 18), maturity_date=expiry)
    assert is_exercise_window_open(
        style_conv, UTCTimestamp(datetime(2027, 6, 18, 16, 30, tzinfo=timezone.utc))
    )
    assert not is_exercise_window_open(
        style_conv, UTCTimestamp(datetime(2027, 6, 18, 17, 5, tzinfo=timezone.utc))
    )
    assert get_exercise_deadline(style_conv).deadline_at == UTCTimestamp(
        datetime(2027, 6, 18, 17, 0, tzinfo=timezone.utc)
    )

    # 1. ITM automatic exercise (ref=85, strike=80 -> intrinsic=5 >= 0.01) -> cash settlement event
    ev_eval = evaluate_automatic_exercise(state, reference_price=Decimal("85"))
    assert ev_eval.should_exercise is True and ev_eval.intrinsic_value == Decimal("5")

    res_itm = process_automatic_exercise(
        state,
        exercise_id="EX.AUTO.1",
        holder_id="HOLDER_1",
        exercise_at=UTCTimestamp(datetime(2027, 6, 18, 16, 45, tzinfo=timezone.utc)),
        reference_price=Decimal("85"),
    )
    assert res_itm.state.status is OptionLifecycleStatus.EXERCISED
    assert res_itm.state.remaining_quantity == Decimal("0")
    assert res_itm.event.event_type is LifecycleEventType.EXERCISE
    assert len(res_itm.derived_events) == 1
    assert res_itm.derived_events[0].event_type is LifecycleEventType.CASH_SETTLEMENT
    assert res_itm.state.outcomes[0].cash_settlement_required is True
    validate_exercise_state(res_itm.state)

    # 2. OTM automatic evaluation (ref=78 < 80) -> records lapse automatically
    res_otm = process_automatic_exercise(
        state,
        exercise_id="EX.AUTO.2",
        holder_id="HOLDER_1",
        exercise_at=UTCTimestamp(datetime(2027, 6, 18, 16, 45, tzinfo=timezone.utc)),
        reference_price=Decimal("78"),
    )
    assert res_otm.state.status is OptionLifecycleStatus.LAPSED
    assert res_otm.state.is_lapsed is True
    assert res_otm.event.event_type is LifecycleEventType.LAPSE
    assert res_otm.derived_events == ()
    validate_exercise_state(res_otm.state)

    # 3. ITM with contrary abandonment instruction -> ABANDONED
    res_ab = process_automatic_exercise(
        state,
        exercise_id="EX.AUTO.3",
        holder_id="HOLDER_1",
        exercise_at=UTCTimestamp(datetime(2027, 6, 18, 16, 45, tzinfo=timezone.utc)),
        reference_price=Decimal("85"),
        contrary_abandonment=True,
    )
    assert res_ab.state.status is OptionLifecycleStatus.ABANDONED
    assert res_ab.state.lapse is not None and res_ab.state.lapse.is_contrary_abandonment is True
    validate_exercise_state(res_ab.state)

    # Direct European manual exercise helper also works on maturity date
    res_eu = exercise_european(
        state,
        exercise_id="EX.EU.1",
        holder_id="HOLDER_1",
        exercise_at=date(2027, 6, 18),
    )
    assert res_eu.state.is_fully_exercised


def test_american_manual_partial_futures_settled_notices_assignment_and_position_creation() -> None:
    """Exercise American option on futures in partial tranches with notices, assignment, and position creation."""
    style_conv = ExerciseStyleConvention(
        style=ExerciseStyle.AMERICAN,
        method=ExerciseMethod.MANUAL,
        exercise_window=american_exercise(
            start_date=date(2027, 3, 1),
            end_date=date(2027, 5, 20),
        ).exercise_window,
        partial_exercise_permitted=True,
        minimum_exercise_multiple=Decimal("10"),
    )
    out_conv = futures_exercise_outcome(
        underlying_contract_reference="SYNTH.FUT.GAS.202706",
        position_ratio=Decimal("1"),
        settlement_convention_id="SETT.FUT.DAILY",
    )
    win = ExerciseWindowSpec(
        window_id="EXWIN.AMER.GAS",
        instrument_id="SYNTH.OPT.GAS.CALL.350",
        start_at=date(2027, 3, 1),
        end_at=date(2027, 5, 20),
    )
    assert get_exercise_window(win).window_id == "EXWIN.AMER.GAS"

    state = ExerciseState(
        instrument_id="SYNTH.OPT.GAS.CALL.350",
        option_right=OptionRight.CALL,
        strike_price=Decimal("3.50"),
        total_quantity=Decimal("100"),
        quantity_unit="contracts",
        style_convention=style_conv,
        outcome_convention=out_conv,
    )

    r_open = open_exercise_window(state, win, opened_at=date(2027, 3, 1))
    state = r_open.state
    assert r_open.event.event_type is LifecycleEventType.EXERCISE_WINDOW_OPEN
    assert can_exercise_american(state, date(2027, 4, 10), window_spec=win)
    assert not can_exercise_american(state, date(2027, 5, 25), window_spec=win)

    # Non-multiple of 10 rejected by eligibility & partial validator
    elig_bad = check_exercise_eligibility(state, exercise_at=date(2027, 4, 10), quantity=Decimal("15"))
    assert elig_bad.eligible is False
    assert not is_exercise_eligible(state, exercise_at=date(2027, 4, 10), quantity=Decimal("15"))

    # Submit exercise notice for 40 contracts, then partial exercise 40 contracts
    r_not = submit_exercise_notice(
        state,
        notice_id="EXNOT.001",
        holder_id="HOLDER_A",
        notice_at=date(2027, 4, 10),
        quantity=Decimal("40"),
        window_spec=win,
    )
    state = r_not.state
    assert len(state.notices) == 1

    r_p1 = process_partial_exercise(
        state,
        exercise_id="EX.P1",
        holder_id="HOLDER_A",
        exercise_at=date(2027, 4, 10),
        exercised_quantity=Decimal("40"),
        notice_id="EXNOT.001",
        window_spec=win,
    )
    state = r_p1.state
    assert state.status is OptionLifecycleStatus.PARTIALLY_EXERCISED
    assert state.exercised_quantity == Decimal("40")
    assert state.remaining_quantity == Decimal("60")
    # Derived futures position creation for CALL holder -> LONG 40 @ strike 3.50
    assert len(r_p1.derived_events) == 1
    assert r_p1.derived_events[0].event_type is LifecycleEventType.POSITION_CREATION
    holder_pos = state.position_instructions[0]
    assert holder_pos.direction is PositionDirection.LONG
    assert holder_pos.quantity == Decimal("40")
    assert holder_pos.entry_price == Decimal("3.50")
    assert holder_pos.underlying_contract_reference == "SYNTH.FUT.GAS.202706"

    # Pro-rata assignment across two short writers (60/40 split of 40 -> 24 and 16)
    alloc = allocate_pro_rata_assignment(
        exercised_quantity=Decimal("40"),
        writer_short_positions={"WRITER_1": Decimal("60"), "WRITER_2": Decimal("40")},
    )
    assert alloc == {"WRITER_1": Decimal("24"), "WRITER_2": Decimal("16")}

    r_a1 = record_assignment(
        state,
        assignment_id="ASG.1",
        exercise_id="EX.P1",
        writer_id="WRITER_1",
        assigned_quantity=Decimal("24"),
        assigned_at=date(2027, 4, 10),
        method=AssignmentMethod.PRO_RATA,
        clearing_house_id="SYNTH_CLEARING",
        source_id="clearing_house",
    )
    state = r_a1.state
    assert r_a1.event.event_type is LifecycleEventType.ASSIGNMENT
    # Assigned writer receives offsetting SHORT futures position instruction
    assert len(r_a1.derived_events) == 1
    assert r_a1.derived_events[0].event_type is LifecycleEventType.POSITION_CREATION
    writer_pos = state.position_instructions[-1]
    assert writer_pos.party_id == "WRITER_1"
    assert writer_pos.direction is PositionDirection.SHORT
    assert writer_pos.quantity == Decimal("24")

    # Over-assigning above exercised quantity (24 + 20 = 44 > 40) fails
    with pytest.raises(ValueError, match="exceeds exercised quantity"):
        record_assignment(
            state,
            assignment_id="ASG.BAD",
            exercise_id="EX.P1",
            writer_id="WRITER_2",
            assigned_quantity=Decimal("20"),
            assigned_at=date(2027, 4, 10),
            source_id="clearing_house",
        )

    # Exercise another 20 via exercise_american / manual, then lapse the remaining 40 at expiry
    state = exercise_american(
        state,
        exercise_id="EX.P2",
        holder_id="HOLDER_A",
        exercise_at=date(2027, 5, 1),
        quantity=Decimal("20"),
        window_spec=win,
    ).state
    assert state.remaining_quantity == Decimal("40")

    r_lapse = record_lapse(state, lapse_id="LAPSE.REM", lapsed_at=date(2027, 5, 20))
    state = r_lapse.state
    assert state.status is OptionLifecycleStatus.LAPSED
    assert state.lapse is not None and state.lapse.lapsed_quantity == Decimal("40")
    assert state.remaining_quantity == Decimal("0")
    validate_exercise_state(state)


def test_bermudan_conditional_physically_settled_and_manual_paths() -> None:
    """Verify Bermudan schedule enforcement, conditional exercise predicate, and physical settlement outcome."""
    berm_dates = (date(2027, 3, 15), date(2027, 6, 15), date(2027, 9, 15))
    style_conv = bermudan_exercise(
        berm_dates,
        method=ExerciseMethod.CONDITIONAL,
    )
    out_conv = physical_exercise_outcome(
        delivery_convention_id="DEL.METALS.WARRANT",
        settlement_convention_id="SETT.PHYS.METALS",
    )

    state = ExerciseState(
        instrument_id="SYNTH.CU.BERM.PUT",
        option_right=OptionRight.PUT,
        strike_price=Decimal("9000"),
        total_quantity=Decimal("25"),
        quantity_unit="tonnes",
        style_convention=style_conv,
        outcome_convention=out_conv,
    )
    assert get_bermudan_exercise_dates(state) == berm_dates
    assert can_exercise_bermudan(state, date(2027, 6, 15))
    assert not can_exercise_bermudan(state, date(2027, 6, 16))

    # Condition not satisfied -> refused
    unsat = ConditionalExerciseCriteria(
        condition_id="COND.BARRIER.1",
        predicate_satisfied=False,
        evaluated_at=date(2027, 6, 15),
        source_id="barrier_monitor",
        description="Knock-in trigger not breached",
    )
    with pytest.raises(ValueError, match="not satisfied"):
        process_conditional_exercise(
            state,
            exercise_id="EX.COND.1",
            holder_id="HOLDER_M",
            exercise_at=date(2027, 6, 15),
            criteria=unsat,
        )

    # Off-schedule Bermudan date refused even when condition satisfied
    sat = ConditionalExerciseCriteria(
        condition_id="COND.BARRIER.1",
        predicate_satisfied=True,
        evaluated_at=date(2027, 6, 15),
        source_id="barrier_monitor",
        description="Knock-in trigger breached",
    )
    with pytest.raises(ValueError, match="not eligible"):
        process_conditional_exercise(
            state,
            exercise_id="EX.COND.BADDATE",
            holder_id="HOLDER_M",
            exercise_at=date(2027, 6, 16),
            criteria=sat,
        )

    # Valid Bermudan conditional exercise -> generates PHYSICAL_SETTLEMENT derived event
    res = process_conditional_exercise(
        state,
        exercise_id="EX.COND.2",
        holder_id="HOLDER_M",
        exercise_at=date(2027, 6, 15),
        criteria=sat,
    )
    assert res.state.status is OptionLifecycleStatus.EXERCISED
    assert res.state.outcomes[0].outcome_type is ExerciseOutcomeType.PHYSICAL_OBLIGATION
    assert res.state.outcomes[0].physical_delivery_required is True
    assert len(res.derived_events) == 1
    assert res.derived_events[0].event_type is LifecycleEventType.PHYSICAL_SETTLEMENT
    validate_exercise_state(res.state)

    # Also exercise manual Bermudan path on a manual Bermudan option
    man_state = ExerciseState(
        instrument_id="SYNTH.CU.BERM.MAN",
        option_right=OptionRight.PUT,
        strike_price=Decimal("9000"),
        total_quantity=Decimal("10"),
        style_convention=bermudan_exercise(berm_dates, method=ExerciseMethod.MANUAL),
        outcome_convention=out_conv,
    )
    r_man = process_manual_exercise(
        man_state,
        exercise_id="EX.MAN.1",
        holder_id="HOLDER_M",
        exercise_at=date(2027, 3, 15),
    )
    assert r_man.state.is_fully_exercised
    r_berm = exercise_bermudan(
        man_state,
        exercise_id="EX.BERM.1",
        holder_id="HOLDER_M",
        exercise_at=date(2027, 9, 15),
    )
    assert r_berm.state.is_fully_exercised
