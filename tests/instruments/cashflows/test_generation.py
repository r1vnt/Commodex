"""Comprehensive unit tests for generation/ — all 8 generation sources, idempotency, and 6-way incremental reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from commodex.instruments.cashflows import (
    AmountCertainty,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    ConditionalAmount,
    FormulaAmount,
    PartyReference,
)
from commodex.instruments.cashflows.generation import (
    CashFlowContext,
    CashFlowGenerationEngine,
    CashFlowGenerator,
    ContractualFormulaInput,
    DeliveryObligationInput,
    ExerciseOutcomeInput,
    ExternalPaymentInput,
    LifecycleEventInput,
    NonMonetaryOutcomeKind,
    PayoffOutcomeInput,
    RevisedObservationInput,
    RevisionHandlingMode,
    ScheduledPaymentInput,
)
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus
from commodex.instruments.payoffs.types import PayoffResult

BUYER = PartyReference(party_id="PARTY-BUYER", role="buyer")
SELLER = PartyReference(party_id="PARTY-SELLER", role="seller")
NOW = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)


@dataclass(frozen=True)
class _StubInstrument:
    instrument_id: str = "INST-BRENT-2026"
    version: str = "1.2.0"
    instrument_type: str = "physical_swap"

    def get_terms(self) -> SimpleNamespace:
        return SimpleNamespace(specification_reference=SimpleNamespace(version="SPEC-2026.1"))


class TestGenerationEngineAllEightSources:
    def test_protocol_conformance_and_all_eight_sources(self) -> None:
        engine = CashFlowGenerationEngine()
        assert isinstance(engine, CashFlowGenerator)
        inst = _StubInstrument()

        payoff_ok = PayoffResult(
            payoff_id="PO-SWAP-Q3",
            status=EvaluationStatus.COMPLETE,
            mode=EvaluationMode.REALISED,
            value=Decimal("25000"),
            currency="USD",
        )
        payoff_pending = PayoffResult(
            payoff_id="PO-SWAP-Q4",
            status=EvaluationStatus.UNRESOLVED,
            mode=EvaluationMode.REALISED,
            value=None,
            currency="USD",
            unresolved_requirements=("brent_q4_average",),
        )

        ctx = CashFlowContext(
            evaluation_time=NOW,
            perspective_party=BUYER,
            payoff_outcomes=(
                PayoffOutcomeInput(
                    obligation_key="swap-q3",
                    obligation_id="OBL-SWAP-Q3",
                    payoff_result=payoff_ok,
                    currency="USD",
                    cashflow_type=CashFlowType.SWAP_SETTLEMENT,
                    nominal_payer=SELLER,
                    nominal_receiver=BUYER,
                    payment_date=date(2026, 10, 5),
                ),
                PayoffOutcomeInput(
                    obligation_key="swap-q4",
                    obligation_id="OBL-SWAP-Q4",
                    payoff_result=payoff_pending,
                    currency="USD",
                    cashflow_type=CashFlowType.SWAP_SETTLEMENT,
                    nominal_payer=SELLER,
                    nominal_receiver=BUYER,
                    payment_date=date(2027, 1, 5),
                ),
            ),
            lifecycle_events=(
                LifecycleEventInput(
                    event_id="EVT-AMEND-1",
                    event_type="amendment_fee",
                    event_date=date(2026, 7, 10),
                    obligation_key="amend-fee-1",
                    obligation_id="OBL-AMEND-1",
                    currency="USD",
                    cashflow_type=CashFlowType.FEE,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 7, 20),
                    amount=Decimal("1500"),
                    event_occurred=True,
                ),
                LifecycleEventInput(
                    event_id="EVT-TERM-OPT",
                    event_type="early_termination_notice",
                    event_date=None,
                    obligation_key="break-fee-pending",
                    obligation_id="OBL-BREAK-1",
                    currency="USD",
                    cashflow_type=CashFlowType.BREAK_FEE,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=None,
                    amount=Decimal("50000"),
                    event_occurred=False,
                ),
            ),
            payment_schedule_entries=(
                ScheduledPaymentInput(
                    schedule_key="sched-jul",
                    obligation_id="OBL-SCHED-JUL",
                    currency="USD",
                    cashflow_type=CashFlowType.CAPACITY_RESERVATION,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 7, 31),
                    amount=Decimal("12000"),
                ),
                ScheduledPaymentInput(
                    schedule_key="sched-aug-unres",
                    obligation_id="OBL-SCHED-AUG",
                    currency="USD",
                    cashflow_type=CashFlowType.CAPACITY_UTILISATION,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=None,
                    amount=None,
                    outstanding_inputs=("metered_aug_volume",),
                    unresolved_date_reason="Awaiting August meter publication",
                ),
            ),
            delivery_obligations=(
                DeliveryObligationInput(
                    delivery_key="cargo-jul-1",
                    obligation_id="OBL-CARGO-1",
                    commodity_id="CRUDE-BRENT",
                    currency="USD",
                    buyer=BUYER,
                    seller=SELLER,
                    payment_date=date(2026, 8, 5),
                    delivered_quantity=Decimal("10000"),
                    quantity_unit="bbl",
                    unit_price=Decimal("82.50"),
                    delivery_confirmed=True,
                ),
            ),
            exercise_outcomes=(
                ExerciseOutcomeInput(
                    exercise_key="opt-ex-1",
                    obligation_id="OBL-EX-POS",
                    currency="USD",
                    holder=BUYER,
                    writer=SELLER,
                    payment_date=date(2026, 8, 1),
                    exercise_confirmed=True,
                    cash_settlement_amount=None,
                    settlement_is_physical_or_position=True,
                    resulting_position_description="Long 10 ICE Brent Oct-26 futures contracts",
                ),
            ),
            contractual_formulas=(
                ContractualFormulaInput(
                    formula_key="bonus-formula",
                    formula_expression="max(volume - 50000, 0) * 0.5",
                    obligation_id="OBL-BONUS",
                    currency="USD",
                    cashflow_type=CashFlowType.REBATE,
                    payer=SELLER,
                    receiver=BUYER,
                    payment_date=date(2026, 12, 31),
                    evaluated_amount=None,
                    outstanding_inputs=("annual_volume",),
                ),
            ),
            external_payment_records=(
                ExternalPaymentInput(
                    payment_id="EXT-WIRE-001",
                    target_obligation_id="OBL-AMEND-1",
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 7, 15),
                    amount=Decimal("1500"),
                    currency="USD",
                    external_reference="SWIFT-99210",
                ),
            ),
        )

        res = engine.generate(inst, ctx)
        assert res.instrument_id == "INST-BRENT-2026"
        assert res.instrument_version == "1.2.0"
        assert res.specification_version == "SPEC-2026.1"

        # Resolved cashflows: swap-q3 (25k), amend-fee (1.5k), sched-jul (12k), cargo-jul-1 (825k) = 4
        # External payment record MUST NOT create a 5th cashflow!
        assert len(res.cashflows) == 4
        assert len(res.settlement_evidence) == 1
        assert res.settlement_evidence[0].matched is True
        assert res.settlement_evidence[0].creates_new_obligation is False

        # Unresolved cashflows: swap-q4 (UnresolvedAmount), sched-aug-unres (UnresolvedAmount), bonus-formula (FormulaAmount)
        assert len(res.unresolved_cashflows) == 3
        assert any(isinstance(cf.amount, FormulaAmount) for cf in res.unresolved_cashflows)
        assert len(res.unresolved_schedules) == 1
        assert res.unresolved_schedules[0].schedule_key == "sched-aug-unres"

        # Conditional obligations: break-fee-pending (ConditionalAmount awaiting lifecycle event)
        assert len(res.conditional_obligations) == 1
        assert isinstance(res.conditional_obligations[0].amount, ConditionalAmount)
        assert len(res.required_lifecycle_events) == 1
        assert res.required_lifecycle_events[0].event_type == "early_termination_notice"

        # Required observations collected across payoff, schedule, and formula
        obs_keys = {o.observation_key for o in res.required_observations}
        assert {"brent_q4_average", "metered_aug_volume", "annual_volume"} <= obs_keys

        # Non-monetary outcomes preserved (physical delivery + option exercise into futures position)
        nm_kinds = {nm.kind for nm in res.non_monetary_outcomes}
        assert NonMonetaryOutcomeKind.PHYSICAL_DELIVERY in nm_kinds
        assert NonMonetaryOutcomeKind.POSITION_ESTABLISHMENT in nm_kinds


class TestIdempotencyAndSixWayIncrementalReconciliation:
    def test_idempotent_rerun_and_all_six_incremental_categories(self) -> None:
        engine = CashFlowGenerationEngine()
        inst = _StubInstrument()

        # Run 1: 4 obligations:
        # - obl-fixed (confirmed 10,000) -> will remain UNCHANGED
        # - obl-unres (unresolved fixing) -> will become RESOLVED_EXISTING
        # - obl-proj (projected 20,000) -> will become RESOLVED_EXISTING + SUPERSEDED_PROJECTION
        # - obl-cancel (confirmed 5,000) -> will become CONTRACTUAL_CANCELLATION
        # - obl-rev (confirmed 40,000) -> will receive ADJUSTMENT_TO_DETERMINED (+2,500 delta)
        ctx1 = CashFlowContext(
            evaluation_time=NOW,
            perspective_party=BUYER,
            payment_schedule_entries=(
                ScheduledPaymentInput(
                    schedule_key="fixed-1",
                    obligation_id="OBL-FIXED",
                    currency="USD",
                    cashflow_type=CashFlowType.FEE,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 8, 1),
                    amount=Decimal("10000"),
                ),
                ScheduledPaymentInput(
                    schedule_key="unres-1",
                    obligation_id="OBL-UNRES",
                    currency="USD",
                    cashflow_type=CashFlowType.SWAP_SETTLEMENT,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 8, 10),
                    amount=None,
                    outstanding_inputs=("platts_jul_avg",),
                ),
                ScheduledPaymentInput(
                    schedule_key="proj-1",
                    obligation_id="OBL-PROJ",
                    currency="USD",
                    cashflow_type=CashFlowType.STORAGE_FEE,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 8, 15),
                    amount=Decimal("20000"),
                    certainty=AmountCertainty.PROJECTED,
                ),
                ScheduledPaymentInput(
                    schedule_key="cancel-1",
                    obligation_id="OBL-CANCEL",
                    currency="USD",
                    cashflow_type=CashFlowType.FEE,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 8, 20),
                    amount=Decimal("5000"),
                ),
                ScheduledPaymentInput(
                    schedule_key="rev-1",
                    obligation_id="OBL-REV",
                    currency="USD",
                    cashflow_type=CashFlowType.DELIVERY_PAYMENT,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 8, 25),
                    amount=Decimal("40000"),
                ),
            ),
        )
        run1 = engine.generate(inst, ctx1)
        assert len(run1.reconciliation_diff.new_obligations) == 5
        assert len(run1.all_active_cashflows) == 5

        # Idempotent re-run with identical inputs + prior_cashflows
        ctx1_repeat = CashFlowContext(
            evaluation_time=NOW,
            perspective_party=BUYER,
            payment_schedule_entries=ctx1.payment_schedule_entries,
            prior_cashflows=run1.all_active_cashflows,
        )
        run1_repeat = engine.generate(inst, ctx1_repeat)
        assert run1_repeat.reconciliation_diff.is_idempotent_noop is True
        assert len(run1_repeat.reconciliation_diff.unchanged) == 5
        assert {c.cashflow_id for c in run1_repeat.all_active_cashflows} == {
            c.cashflow_id for c in run1.all_active_cashflows
        }

        # Find the stable ID of rev-1 for RevisedObservationInput
        rev_cf = next(c for c in run1.all_active_cashflows if c.obligation_id == "OBL-REV")

        # Run 2: trigger ALL SIX incremental change categories in one evaluation!
        ctx2 = CashFlowContext(
            evaluation_time=datetime(2026, 8, 5, 12, 0, tzinfo=timezone.utc),
            perspective_party=BUYER,
            prior_cashflows=run1.all_active_cashflows,
            payment_schedule_entries=(
                # 1. UNCHANGED
                ctx1.payment_schedule_entries[0],
                # 2. RESOLVED_EXISTING (previously unresolved -> now known 18,000)
                ScheduledPaymentInput(
                    schedule_key="unres-1",
                    obligation_id="OBL-UNRES",
                    currency="USD",
                    cashflow_type=CashFlowType.SWAP_SETTLEMENT,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 8, 10),
                    amount=Decimal("18000"),
                ),
                # 3. RESOLVED_EXISTING + SUPERSEDED_PROJECTION (projected 20k -> confirmed 21,500)
                ScheduledPaymentInput(
                    schedule_key="proj-1",
                    obligation_id="OBL-PROJ",
                    currency="USD",
                    cashflow_type=CashFlowType.STORAGE_FEE,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 8, 15),
                    amount=Decimal("21500"),
                    certainty=AmountCertainty.KNOWN,
                ),
                # 4. Determined rev-1 stays unchanged while revised observation adds delta adjustment
                ctx1.payment_schedule_entries[4],
                # 5. NEW_OBLIGATION
                ScheduledPaymentInput(
                    schedule_key="new-1",
                    obligation_id="OBL-NEW",
                    currency="USD",
                    cashflow_type=CashFlowType.HANDLING_FEE,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=date(2026, 8, 28),
                    amount=Decimal("3000"),
                ),
            ),
            # 6. CONTRACTUAL_CANCELLATION via lifecycle event
            lifecycle_events=(
                LifecycleEventInput(
                    event_id="EVT-CANCEL-1",
                    event_type="obligation_cancellation",
                    event_date=date(2026, 8, 4),
                    obligation_key="cancel-event-1",
                    cancels_obligation_id="OBL-CANCEL",
                    currency="USD",
                    cashflow_type=CashFlowType.CANCELLATION_FEE,
                    payer=BUYER,
                    receiver=SELLER,
                    payment_date=None,
                    amount=None,
                    event_occurred=True,
                ),
            ),
            # Revised observation on determined rev-1 (40,000 -> 42,500 => +2,500 adjustment cashflow)
            revised_observations=(
                RevisedObservationInput(
                    revision_key="meter-run-sf",
                    prior_cashflow_id=rev_cf.cashflow_id,
                    revised_amount=Decimal("42500"),
                    currency="USD",
                    payment_date=date(2026, 9, 1),
                    observation_reference="ELEXON-SF-RUN",
                    revision_reason="Settlement run reconciliation +2,500",
                    handling_mode=RevisionHandlingMode.DELTA_ADJUSTMENT,
                ),
            ),
        )

        run2 = engine.generate(inst, ctx2)
        diff = run2.reconciliation_diff
        assert diff.is_idempotent_noop is False
        assert len(diff.new_obligations) == 1
        assert diff.new_obligations[0].obligation_id == "OBL-NEW"
        assert len(diff.resolved_existing) == 2  # unres-1 and proj-1
        assert len(diff.superseded_projections) == 1  # proj-1 prior projection superseded
        assert diff.superseded_projections[0].status is CashFlowStatus.SUPERSEDED
        assert len(diff.adjustments) == 1
        assert diff.adjustments[0].cashflow_type is CashFlowType.ADJUSTMENT
        assert diff.adjustments[0].amount.value == Decimal("2500")
        assert diff.adjustments[0].direction is CashFlowDirection.PAY
        assert len(diff.cancellations) == 1
        assert diff.cancellations[0].status is CashFlowStatus.CANCELLED
        assert diff.cancellations[0].obligation_id == "OBL-CANCEL"
        assert len(diff.unchanged) == 2  # fixed-1 and original rev-1 preserved unchanged
