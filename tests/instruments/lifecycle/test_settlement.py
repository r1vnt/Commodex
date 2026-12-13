"""Tests for Section 14 — Settlement lifecycle (commodex.instruments.lifecycle.settlement)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.core.conventions.settlement.types import SettlementPeriod
from commodex.instruments.lifecycle.settlement import (
    CashObligation,
    PhysicalObligation,
    SettlementDateSchedule,
    SettlementLifecycleEventKind,
    SettlementLifecycleStatus,
    SettlementMethod,
    SettlementState,
    confirm_settlement,
    mark_settlement_due,
    reconcile_settlement_state,
    record_daily_settlement,
    record_exercise_settlement,
    record_failed_settlement,
    record_final_settlement,
    record_final_variation,
    record_hybrid_settlement,
    record_intraday_variation,
    record_option_premium_settlement,
    record_periodic_swap_settlement,
    record_physical_settlement,
    record_provisional_settlement,
    record_settlement_correction,
    record_settlement_election,
    record_settlement_price,
    record_settlement_quantity,
    record_settlement_reversal,
    record_true_up_settlement,
    resolve_settlement_due_date,
    validate_settlement_state,
)


def _cash_ob(ob_id: str, amount: Decimal, due: date, payer: str = "BUYER", receiver: str = "SELLER") -> CashObligation:
    return CashObligation(
        obligation_id=ob_id,
        contract_id="SYNTH.BRENT.202707",
        payer_id=payer,
        receiver_id=receiver,
        due_date=due,
        convention_id="SETT.CASH.CRUDE",
        reference_version="1.0.0",
        amount=amount,
        currency="USD",
    )


def _phys_ob(ob_id: str, qty: Decimal, due: date) -> PhysicalObligation:
    return PhysicalObligation(
        obligation_id=ob_id,
        contract_id="SYNTH.BRENT.202707",
        payer_id="SELLER",
        receiver_id="BUYER",
        due_date=due,
        convention_id="SETT.PHYS.CRUDE",
        reference_version="1.0.0",
        quantity=qty,
        quantity_unit="bbl",
        commodity_id="CRUDE_OIL",
        delivery_location="SULLOM_VOE",
        delivery_period=SettlementPeriod(date(2027, 7, 1), date(2027, 7, 31)),
    )


def test_section_14_2_eight_distinct_settlement_dates_and_brent_style_election() -> None:
    """Verify all 8 settlement dates remain independent and support EFP vs cash index election."""
    state = SettlementState(
        instrument_id="SYNTH.BRENT.202707",
        default_method=SettlementMethod.OPTIONAL,
        settlement_convention_id="SETT.BRENT.OPT",
    )

    # 1. Record settlement reference date (May 28) separately from price publication timestamp (May 29 12:00 UTC)
    r_px = record_settlement_price(
        state,
        price=Decimal("82.45"),
        reference_date=date(2027, 5, 28),
        published_at=UTCTimestamp(datetime(2027, 5, 29, 12, 0, tzinfo=timezone.utc)),
        currency="USD",
        price_unit="bbl",
        benchmark_id="BENCH.BRENT.INDEX",
        source_id="exchange_index",
    )
    state = r_px.state

    # 2. Contractual election: CASH against index (or EFP physical)
    r_el = record_settlement_election(
        state,
        election_id="ELEC.001",
        electing_party_id="TRADER_A",
        elected_method=SettlementMethod.CASH,
        elected_at=date(2027, 5, 28),
        mechanism_code="BRENT_INDEX_CASH",
        permitted_methods=(SettlementMethod.CASH, SettlementMethod.PHYSICAL),
    )
    state = r_el.state
    assert state.effective_method is SettlementMethod.CASH

    # 3. Record settlement quantity & resolve due date (2 calendar days after calc date)
    state = record_settlement_quantity(
        state,
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        recorded_at=date(2027, 5, 29),
        source_id="clearing_house",
    ).state
    due = resolve_settlement_due_date(date(2027, 5, 29), lag_days=2, use_business_days=False)
    assert due == date(2027, 5, 31)

    # 4. Daily variation, intraday variation, final variation, and final settlement with distinct dates
    state = record_daily_settlement(
        state,
        record_id="REC.DAILY.1",
        reference_date=date(2027, 5, 27),
        calculation_date=date(2027, 5, 27),
        due_date=date(2027, 5, 28),
        obligations=(_cash_ob("OB.VM.1", Decimal("500"), date(2027, 5, 28)),),
    ).state
    state = confirm_settlement(
        state,
        record_id="REC.DAILY.1",
        confirmed_at=date(2027, 5, 28),
        cash_payment_date=date(2027, 5, 28),
        source_id="clearing_bank",
    ).state

    state = record_intraday_variation(
        state,
        record_id="REC.INTRA.1",
        reference_date=date(2027, 5, 28),
        calculation_at=UTCTimestamp(datetime(2027, 5, 28, 14, 0, tzinfo=timezone.utc)),
        due_at=UTCTimestamp(datetime(2027, 5, 28, 16, 0, tzinfo=timezone.utc)),
        obligations=(_cash_ob("OB.IVM.1", Decimal("200"), date(2027, 5, 28)),),
    ).state
    state = confirm_settlement(
        state,
        record_id="REC.INTRA.1",
        confirmed_at=UTCTimestamp(datetime(2027, 5, 28, 15, 45, tzinfo=timezone.utc)),
        cash_payment_date=date(2027, 5, 28),
        source_id="clearing_bank",
    ).state

    state = record_final_variation(
        state,
        record_id="REC.FVAR.1",
        reference_date=date(2027, 5, 28),
        calculation_date=date(2027, 5, 29),
        due_date=date(2027, 5, 31),
        final_settlement_date=date(2027, 6, 1),
        obligations=(_cash_ob("OB.FVM.1", Decimal("300"), date(2027, 5, 31)),),
    ).state
    state = mark_settlement_due(state, record_id="REC.FVAR.1", due_at=date(2027, 5, 31)).state

    # Record final settlement with physical & cash dates all explicitly distinct
    final_dates = SettlementDateSchedule(
        settlement_reference_date=date(2027, 5, 28),
        settlement_price_publication_date=UTCTimestamp(datetime(2027, 5, 29, 12, 0, tzinfo=timezone.utc)),
        settlement_calculation_date=date(2027, 5, 29),
        settlement_due_date=date(2027, 5, 31),
        cash_payment_date=date(2027, 6, 1),
        physical_settlement_date=date(2027, 7, 15),
        final_settlement_date=date(2027, 6, 1),
    )
    state = record_final_settlement(
        state,
        record_id="REC.FINAL.1",
        dates=final_dates,
        obligations=(_cash_ob("OB.FINAL.1", Decimal("1000"), date(2027, 5, 31)),),
        source_id="clearing_house",
    ).state

    state = confirm_settlement(
        state,
        record_id="REC.FVAR.1",
        confirmed_at=date(2027, 6, 1),
        cash_payment_date=date(2027, 6, 1),
        source_id="clearing_bank",
    ).state
    state = confirm_settlement(
        state,
        record_id="REC.FINAL.1",
        confirmed_at=date(2027, 6, 2),
        cash_payment_date=date(2027, 6, 1),
        physical_settlement_date=date(2027, 7, 15),
        mark_completed=True,
        source_id="clearing_bank",
    ).state

    assert state.status is SettlementLifecycleStatus.COMPLETED
    # Confirm all 8 distinct dates are preserved independently!
    assert state.dates.settlement_reference_date == date(2027, 5, 28)
    assert state.dates.settlement_price_publication_date == UTCTimestamp(
        datetime(2027, 5, 29, 12, 0, tzinfo=timezone.utc)
    )
    assert state.dates.settlement_calculation_date == date(2027, 5, 29)
    assert state.dates.settlement_due_date == date(2027, 5, 31)
    assert state.dates.cash_payment_date == date(2027, 6, 1)
    assert state.dates.physical_settlement_date == date(2027, 7, 15)
    assert state.dates.final_settlement_date == date(2027, 6, 1)
    assert state.dates.settlement_completion_date == date(2027, 6, 2)

    report = reconcile_settlement_state(state)
    assert report.is_fully_discharged is True
    assert report.discrepancies == ()
    validate_settlement_state(state)


def test_section_14_3_all_settlement_events_provisional_true_up_hybrid_correction_reversal_and_failure() -> None:
    """Exercise swap, premium, exercise, physical, hybrid, provisional, true-up, correction, reversal, and failure."""
    state = SettlementState(
        instrument_id="SYNTH.CONC.CU.2027Q3",
        default_method=SettlementMethod.HYBRID,
    )

    # Periodic swap, option premium, exercise-generated, physical, and hybrid records
    d_base = SettlementDateSchedule(
        settlement_calculation_date=date(2027, 7, 5),
        settlement_due_date=date(2027, 7, 7),
    )
    r_swap = record_periodic_swap_settlement(
        state,
        record_id="REC.SWAP.1",
        dates=d_base,
        cash_obligations=(_cash_ob("OB.SW.1", Decimal("2500"), date(2027, 7, 7)),),
    )
    assert r_swap.event.payload["settlement_event_kind"] == SettlementLifecycleEventKind.PERIODIC_SWAP_SETTLEMENT.value

    r_prem = record_option_premium_settlement(
        r_swap.state,
        record_id="REC.PREM.1",
        dates=d_base,
        cash_obligations=(_cash_ob("OB.PR.1", Decimal("1200"), date(2027, 7, 7)),),
    )
    assert r_prem.event.payload["settlement_event_kind"] == SettlementLifecycleEventKind.OPTION_PREMIUM_SETTLEMENT.value

    r_ex = record_exercise_settlement(
        r_prem.state,
        record_id="REC.EX.1",
        dates=d_base,
        cash_obligations=(_cash_ob("OB.EX.1", Decimal("4000"), date(2027, 7, 7)),),
    )
    assert r_ex.event.payload["settlement_event_kind"] == SettlementLifecycleEventKind.EXERCISE_GENERATED_SETTLEMENT.value

    r_phys = record_physical_settlement(
        r_ex.state,
        record_id="REC.PHYS.1",
        dates=SettlementDateSchedule(physical_settlement_date=date(2027, 7, 10)),
        physical_obligations=(_phys_ob("OB.PH.1", Decimal("500"), date(2027, 7, 10)),),
        source_id="terminal",
    )
    assert r_phys.event.payload["settlement_event_kind"] == SettlementLifecycleEventKind.PHYSICAL_DELIVERY_SETTLEMENT.value

    r_hyb = record_hybrid_settlement(
        r_phys.state,
        record_id="REC.HYB.1",
        dates=SettlementDateSchedule(
            physical_settlement_date=date(2027, 7, 12),
            cash_payment_date=date(2027, 7, 14),
        ),
        cash_obligations=(_cash_ob("OB.HYB.C", Decimal("50000"), date(2027, 7, 14)),),
        physical_obligations=(_phys_ob("OB.HYB.P", Decimal("1000"), date(2027, 7, 12)),),
        source_id="ops_desk",
    )
    state = r_hyb.state

    # Provisional settlement preserved immutably when true-up is recorded (final < provisional flips payer/receiver)
    r_prov = record_provisional_settlement(
        state,
        record_id="REC.PROV.1",
        dates=SettlementDateSchedule(
            settlement_calculation_date=date(2027, 7, 15),
            settlement_due_date=date(2027, 7, 20),
        ),
        obligations=(_cash_ob("OB.PROV.1", Decimal("100000"), date(2027, 7, 20)),),
        source_id="invoice_desk",
    )
    state = r_prov.state
    assert r_prov.event.payload["settlement_event_kind"] == SettlementLifecycleEventKind.PROVISIONAL_SETTLEMENT.value

    r_tu = record_true_up_settlement(
        state,
        record_id="REC.TRUEUP.1",
        provisional_record_id="REC.PROV.1",
        provisional_amount=Decimal("100000"),
        final_amount=Decimal("94500"),
        currency="USD",
        payer_id="BUYER",
        receiver_id="SELLER",
        due_date=date(2027, 8, 5),
        convention_id="SETT.PROV.CONC",
        reference_version="1.0.0",
        calculated_at=date(2027, 8, 1),
        source_id="final_assay_desk",
    )
    state = r_tu.state
    assert r_tu.event.payload["settlement_event_kind"] == SettlementLifecycleEventKind.TRUE_UP_SETTLEMENT.value
    # Original provisional record untouched
    assert state.get_record("REC.PROV.1").cash_obligations[0].amount == Decimal("100000")  # type: ignore[union-attr]
    # True-up delta = -5500 -> SELLER refunds 5500 to BUYER
    tu_ob = r_tu.record.cash_obligations[0]  # type: ignore[union-attr]
    assert tu_ob.amount == Decimal("5500")
    assert tu_ob.payer_id == "SELLER" and tu_ob.receiver_id == "BUYER"

    # Correction, reversal, and failure tracking
    r_corr = record_settlement_correction(
        state,
        record_id="REC.SWAP.1.CORR",
        supersedes_record_id="REC.SWAP.1",
        dates=d_base,
        obligations=(_cash_ob("OB.SW.1C", Decimal("2600"), date(2027, 7, 7)),),
        reason="Corrected fixing price",
        source_id="ops_desk",
    )
    state = r_corr.state
    assert state.get_record("REC.SWAP.1").status is SettlementLifecycleStatus.SUPERSEDED  # type: ignore[union-attr]

    r_rev = record_settlement_reversal(
        state,
        record_id="REC.PREM.1.REV",
        reverses_record_id="REC.PREM.1",
        reversed_at=date(2027, 7, 6),
        reason="Duplicate booking",
        source_id="ops_desk",
    )
    state = r_rev.state
    assert state.get_record("REC.PREM.1").status is SettlementLifecycleStatus.REVERSED  # type: ignore[union-attr]

    r_fail = record_failed_settlement(
        state,
        record_id="REC.EX.1",
        failed_at=date(2027, 7, 7),
        reason="Insufficient settlement bank balance",
        source_id="payment_agent",
    )
    state = r_fail.state
    assert r_fail.event.payload["settlement_event_kind"] == SettlementLifecycleEventKind.FAILED_SETTLEMENT.value
    assert state.status is SettlementLifecycleStatus.FAILED

    report = reconcile_settlement_state(state)
    assert report.failed_records == 1
    assert report.is_fully_discharged is False
    validate_settlement_state(state)

    # Validation refuses COMPLETED state while failed record exists
    with pytest.raises(ValueError, match="FAILED"):
        validate_settlement_state(
            SettlementState(
                instrument_id=state.instrument_id,
                status=SettlementLifecycleStatus.COMPLETED,
                records=state.records,
            )
        )
