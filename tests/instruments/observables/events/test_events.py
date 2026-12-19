"""Unit tests for Section 27 — Event observables (observables/events/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.events import (
    BarrierEventObservation,
    BarrierKind,
    BarrierMonitoringBasis,
    ConfirmationOutcome,
    DisruptionCategory,
    DocumentaryEventKind,
    EventObservation,
    EventObservationKind,
    OperationalEventKind,
    ThresholdDirection,
    ThresholdObservation,
    evaluate_barrier_event,
    evaluate_threshold_event,
    record_confirmation,
    record_delivery_confirmation,
    record_disruption_event,
    record_documentary_event,
    record_event_occurrence,
    record_exercise_confirmation,
    record_operational_event,
    record_payment_confirmation,
    record_registry_confirmation,
    record_settlement_confirmation,
    validate_barrier_observation,
    validate_delivery_confirmation,
    validate_payment_confirmation,
    validate_threshold_observation,
)


def _utc(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, 0, tzinfo=timezone.utc)


def test_all_fifteen_event_modules_importable() -> None:
    modules = (
        "types",
        "occurrence",
        "confirmation",
        "threshold",
        "barrier",
        "disruption",
        "delivery_confirmation",
        "payment_confirmation",
        "exercise_confirmation",
        "settlement_confirmation",
        "registry_confirmation",
        "operational_event",
        "documentary_event",
        "validation",
    )
    base = "commodex.instruments.observables.events"
    pkg = importlib.import_module(base)
    assert hasattr(pkg, "EventObservation")
    for mod in modules:
        imported = importlib.import_module(f"{base}.{mod}")
        assert imported is not None


def test_section_27_1_barrier_threshold_and_consistency_validation() -> None:
    # Barrier crossed (Up-and-Out touched at $95/bbl)
    barrier_hit = evaluate_barrier_event(
        "BAR-1",
        underlying_reference="CRUDE_DEC26",
        barrier_kind=BarrierKind.UP_AND_OUT,
        barrier_level=Decimal("95"),
        observed_level=Decimal("95"),
        unit="USD/bbl",
        observed_at=_utc(2026, 7, 1, 18),
        monitoring_basis=BarrierMonitoringBasis.DAILY_SETTLEMENT,
        inclusive_touch=True,
    )
    assert barrier_hit.is_breached is True
    assert validate_barrier_observation(barrier_hit).is_valid

    # Strict cross (inclusive_touch=False) does not trigger on exact equality
    barrier_miss = evaluate_barrier_event(
        "BAR-2",
        underlying_reference="CRUDE_DEC26",
        barrier_kind=BarrierKind.UP_AND_OUT,
        barrier_level=Decimal("95"),
        observed_level=Decimal("95"),
        unit="USD/bbl",
        observed_at=_utc(2026, 7, 1, 18),
        inclusive_touch=False,
    )
    assert barrier_miss.is_breached is False

    # Contradictory barrier observation is caught by validator
    bad_bar = BarrierEventObservation(
        barrier_event_id="BAR-BAD",
        underlying_reference="CRUDE_DEC26",
        barrier_kind=BarrierKind.DOWN_AND_IN,
        barrier_level=Decimal("60"),
        observed_level=Decimal("70"),
        unit="USD/bbl",
        is_breached=True,
        observed_at=_utc(2026, 7, 1, 18),
    )
    assert "BARRIER_BREACH_INCONSISTENT" in validate_barrier_observation(bad_bar).error_codes

    # Parametric threshold exceeded (e.g. HDD > 500)
    thresh = evaluate_threshold_event(
        "THR-1",
        observable_reference="WEATHER.STN_A.CUM_HDD",
        observed_value=Decimal("525"),
        threshold_level=Decimal("500"),
        unit="HDD(C)",
        direction=ThresholdDirection.STRICTLY_ABOVE,
        observed_at=_utc(2026, 2, 1, 0),
    )
    assert thresh.is_triggered is True
    assert validate_threshold_observation(thresh).is_valid

    bad_thr = ThresholdObservation(
        threshold_event_id="THR-BAD",
        observable_reference="WEATHER.STN_A.CUM_HDD",
        observed_value=Decimal("450"),
        threshold_level=Decimal("500"),
        unit="HDD(C)",
        direction=ThresholdDirection.STRICTLY_ABOVE,
        is_triggered=True,
        observed_at=_utc(2026, 2, 1, 0),
    )
    assert "THRESHOLD_TRIGGER_INCONSISTENT" in validate_threshold_observation(bad_thr).error_codes


def test_section_27_1_all_confirmations_occurrences_disruptions_and_events() -> None:
    base = EventObservation(
        event_observation_id="EV-BASE-1",
        event_kind=EventObservationKind.OCCURRENCE,
        occurred=True,
        observed_at=_utc(2026, 8, 1, 12),
    )
    assert base.occurred is True

    occ = record_event_occurrence(
        "OCC-1",
        condition_reference="STRUCTURED_KNOCKIN_COND",
        occurred=True,
        observed_at=_utc(2026, 8, 1, 12),
    )
    conf = record_confirmation(
        "CONF-1",
        target_reference="OBL-1",
        outcome=ConfirmationOutcome.CONFIRMED,
        confirmed_at=_utc(2026, 8, 1, 13),
    )
    assert occ.occurred is True
    assert conf.is_confirmed is True

    disr = record_disruption_event(
        "DISR-1",
        category=DisruptionCategory.PRICE_SOURCE_DISRUPTION,
        started_at=_utc(2026, 8, 2, 9),
        affected_reference="BENCHMARK_EX_CRUDE",
    )
    assert disr.category is DisruptionCategory.PRICE_SOURCE_DISRUPTION

    # Delivery confirmation (strictly observational)
    deliv = record_delivery_confirmation(
        "DEL-CONF-1",
        delivery_reference="DELIV-2026-001",
        commodity="crude_oil",
        delivered_quantity=Decimal("500000"),
        unit="bbl",
        completed_at=_utc(2026, 8, 5, 16),
        confirmed_at=_utc(2026, 8, 5, 18),
    )
    assert validate_delivery_confirmation(deliv).is_valid

    bad_deliv = record_delivery_confirmation(
        "DEL-CONF-BAD",
        delivery_reference="DELIV-2026-001",
        commodity="crude_oil",
        delivered_quantity=Decimal("500000"),
        unit="bbl",
        completed_at=_utc(2026, 8, 5, 18),
        confirmed_at=_utc(2026, 8, 5, 16),
    )
    assert "CONFIRMATION_PRECEDES_COMPLETION" in validate_delivery_confirmation(bad_deliv).error_codes

    # Payment confirmation (strictly observational, does not mutate obligations)
    pay = record_payment_confirmation(
        "PAY-CONF-1",
        payment_reference="WIRE-2026-8891",
        amount=Decimal("37500000"),
        currency="USD",
        confirmed_at=_utc(2026, 8, 10, 15),
        value_date=date(2026, 8, 10),
    )
    assert validate_payment_confirmation(pay).is_valid

    pending_pay = record_payment_confirmation(
        "PAY-PEND",
        payment_reference="WIRE-2026-8892",
        amount=Decimal("1000"),
        currency="USD",
        confirmed_at=_utc(2026, 8, 10, 15),
        outcome=ConfirmationOutcome.PENDING,
    )
    assert "PAYMENT_NOT_CONFIRMED" in validate_payment_confirmation(pending_pay).error_codes

    # Exercise, settlement, registry, operational, and documentary observations
    ex = record_exercise_confirmation(
        "EX-CONF-1",
        option_reference="OPT-CRUDE-DEC26-80C",
        exercised_quantity=Decimal("100"),
        unit="lots",
        confirmed_at=_utc(2026, 11, 15, 19),
        is_automatic=True,
    )
    sett = record_settlement_confirmation(
        "SETT-CONF-1",
        settlement_reference="SETT-2026-101",
        settlement_method="cash",
        confirmed_at=_utc(2026, 11, 18, 16),
        cash_amount=Decimal("125000"),
        currency="USD",
    )
    reg = record_registry_confirmation(
        "REG-CONF-1",
        registry_reference="UNION_REGISTRY",
        action_type="transfer",
        transaction_reference="TX-EU-9911",
        confirmed_at=_utc(2026, 8, 12, 11),
        quantity=Decimal("5000"),
        unit="tCO2e",
    )
    op_evt = record_operational_event(
        "OP-EVT-1",
        facility_reference="PIPE-INTERCONNECTOR-1",
        event_kind=OperationalEventKind.SERVICE_INTERRUPTED,
        occurred_at=_utc(2026, 8, 14, 4),
    )
    doc_evt = record_documentary_event(
        "DOC-EVT-1",
        document_reference="BL-2026-0099",
        event_kind=DocumentaryEventKind.BILL_OF_LADING_RECEIVED,
        occurred_at=_utc(2026, 8, 15, 10),
        is_compliant_presentation=True,
    )
    assert ex.is_automatic is True
    assert sett.cash_amount == Decimal("125000")
    assert reg.quantity == Decimal("5000")
    assert op_evt.event_kind is OperationalEventKind.SERVICE_INTERRUPTED
    assert doc_evt.event_kind is DocumentaryEventKind.BILL_OF_LADING_RECEIVED

    with pytest.raises(TypeError, match="float"):
        record_payment_confirmation(
            "PAY-FLOAT",
            payment_reference="W",
            amount=100.5,  # type: ignore[arg-type]
            currency="USD",
            confirmed_at=_utc(2026, 8, 10, 15),
        )
