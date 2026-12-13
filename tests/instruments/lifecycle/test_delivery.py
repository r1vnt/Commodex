"""Comprehensive tests for commodex.instruments.lifecycle.delivery (Section 10)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.core.conventions.delivery import (
    DeliveryToleranceConvention,
    DocumentCategory,
    PhysicalDeliveryMechanism,
    RiskTransferTrigger,
    TitleTransferTrigger,
)
from commodex.core.conventions.quality import QualitySpecification
from commodex.instruments.lifecycle.delivery import (
    AssayRecord,
    DeliveryLifecycleStatus,
    DeliveryMilestoneType,
    DeliveryMode,
    DeliveryObligationState,
    DeliveryRecord,
    DeliveryWindowSpec,
    EntitlementTransferKind,
    InspectionRecord,
    ScheduledTranche,
    accept_delivery,
    calculate_scheduled_flow_quantity,
    commence_delivery,
    complete_delivery,
    compute_delivery_progress,
    confirm_delivered_quality,
    confirm_delivered_quantity,
    confirm_first_delivery,
    confirm_last_delivery,
    correct_delivery_record,
    create_delivery_schedule_plan,
    create_tranche_event,
    end_delivery,
    is_within_delivery_window,
    reconcile_delivery,
    record_assay,
    record_cargo_milestone,
    record_continuous_flow,
    record_discrete_delivery,
    record_documentary_event,
    record_entitlement_transfer,
    record_inspection,
    record_partial_delivery,
    record_risk_transfer,
    record_title_transfer,
    record_tranche_delivery,
    reject_delivery,
    schedule_first_delivery,
    schedule_last_delivery,
    validate_delivery_state,
)


def test_section_10_4_partial_delivery_example_units_tolerance_and_corrections() -> None:
    # Exact Section 10.4 example: 50,000 t contracted -> 32,500 t accepted (65% delivered, 17,500 t outstanding, PARTIAL)
    state = DeliveryObligationState(
        obligation_id="OB.CARGO.50K",
        instrument_id="COMMODEX:IRON:CARGO50K",
        contracted_quantity=Decimal("50000"),
        quantity_unit="tonne",
        mode=DeliveryMode.DISCRETE,
        mechanism=PhysicalDeliveryMechanism.VESSEL_DISCHARGE,
        tolerance=DeliveryToleranceConvention.symmetric_fraction(Decimal("0.05")),  # [47,500 .. 52,500]
    )

    # First partial delivery: 20,000 tonnes at PORT_A -> fully accepted
    r1 = record_discrete_delivery(
        state,
        delivery_id="DEL.1",
        quantity=Decimal("20000"),
        quantity_unit="tonne",
        delivered_at=date(2027, 6, 10),
        delivery_location="PORT_A",
        source_id="port_ops",
        accepted_quantity=Decimal("20000"),
    )
    state = r1.state

    # Second partial delivery in kilograms (15,000,000 kg == 15,000 t via Core Units!) at PORT_B
    # Partially accepted: 12,500 t accepted, 2,500 t rejected
    r2 = record_discrete_delivery(
        state,
        delivery_id="DEL.2",
        quantity=Decimal("15000000"),
        quantity_unit="kg",
        delivered_at=date(2027, 6, 15),
        delivery_location="PORT_B",
        source_id="port_ops",
    )
    state = r2.state
    state = accept_delivery(
        state,
        delivery_id="DEL.2",
        accepted_quantity=Decimal("12500"),
        quantity_unit="tonne",
        accepted_at=date(2027, 6, 16),
        accepted_by="BUYER_OPS",
        source_id="acceptance_note",
    ).state
    state = reject_delivery(
        state,
        delivery_id="DEL.2",
        rejected_quantity=Decimal("2500"),
        quantity_unit="tonne",
        reason="Moisture above limit on hold #4",
        rejected_at=date(2027, 6, 16),
        rejected_by="BUYER_OPS",
        source_id="rejection_note",
    ).state

    prog = compute_delivery_progress(state)
    assert prog.contracted_quantity == Decimal("50000")
    assert prog.cumulative_accepted == Decimal("32500")
    assert prog.cumulative_rejected == Decimal("2500")
    assert prog.outstanding_quantity == Decimal("17500")
    assert prog.delivered_percent == Decimal("65")
    assert prog.derived_status is DeliveryLifecycleStatus.PARTIAL
    assert set(state.delivery_locations) == {"PORT_A", "PORT_B"}

    # Reconciliation flags shortfall beyond +/- 5% tolerance (min permitted = 47,500 -> shortfall = 15,000)
    recon_short = reconcile_delivery(state)
    assert recon_short.within_tolerance is False
    assert recon_short.shortfall_beyond_tolerance == Decimal("15000")
    assert recon_short.recommended_status is DeliveryLifecycleStatus.SHORTFALL

    # Third delivery brings accepted total to 48,000 t (within +/- 5% tolerance [47,500, 52,500]!)
    state = record_discrete_delivery(
        state,
        delivery_id="DEL.3",
        quantity=Decimal("15500"),
        quantity_unit="tonne",
        delivered_at=date(2027, 6, 22),
        delivery_location="PORT_B",
        source_id="port_ops",
        accepted_quantity=Decimal("15500"),
    ).state
    recon_ok = reconcile_delivery(state)
    assert recon_ok.cumulative_accepted == Decimal("48000")
    assert recon_ok.within_tolerance is True

    # Immutable delivery correction supersedes DEL.3 -> 53,000 t total triggers EXCESS beyond 52,500 max!
    corr_rec = DeliveryRecord(
        delivery_id="DEL.3.REV1",
        instrument_id=state.instrument_id,
        quantity=Decimal("20500"),
        quantity_unit="tonne",
        accepted_quantity=Decimal("20500"),
        delivered_at=date(2027, 6, 22),
        delivery_location="PORT_B",
        source_id="surveyor_revision",
    )
    corr_res = correct_delivery_record(
        state,
        original_delivery_id="DEL.3",
        replacement=corr_rec,
        reason="Draft survey recount",
    )
    recon_excess = reconcile_delivery(corr_res.state)
    assert recon_excess.cumulative_accepted == Decimal("53000")
    assert recon_excess.excess_beyond_tolerance == Decimal("500")
    assert recon_excess.recommended_status is DeliveryLifecycleStatus.EXCESS


def test_section_10_2_full_physical_milestones_quality_title_risk_and_completion() -> None:
    assert len(DeliveryMilestoneType) == 18

    state = DeliveryObligationState(
        obligation_id="OB.CRUDE.1",
        instrument_id="COMMODEX:CRUDE:2027M06",
        contracted_quantity=Decimal("10000"),
        quantity_unit="bbl",
        mode=DeliveryMode.DISCRETE,
        mechanism=PhysicalDeliveryMechanism.VESSEL_LOADING,
    )
    # First/Last delivery milestones & window
    state = schedule_first_delivery(state, first_delivery_date=date(2027, 6, 1)).state
    state = schedule_last_delivery(state, last_delivery_date=date(2027, 6, 30)).state
    state = confirm_first_delivery(state, occurred_date=date(2027, 6, 1), source_id="ops").state
    state = confirm_last_delivery(state, occurred_date=date(2027, 6, 30), source_id="ops").state
    win = DeliveryWindowSpec("WIN.DEL", state.instrument_id, date(2027, 6, 1), date(2027, 6, 30))
    assert is_within_delivery_window(win, date(2027, 6, 15)) is True

    # Tranche plan & execution
    tr = ScheduledTranche("TR.1", date(2027, 6, 10), Decimal("10000"), "bbl", "TERMINAL_1")
    plan = create_delivery_schedule_plan(plan_id="PLAN.1", instrument_id=state.instrument_id, quantity_unit="bbl", tranches=(tr,))
    assert plan.total_scheduled_quantity == Decimal("10000")
    assert create_tranche_event(state, tr).payload["tranche_id"] == "TR.1"

    # Commence -> Loading/Discharge milestones -> Inspection & Assay -> Documentary -> Quantity & Quality confirmation
    state = commence_delivery(state, started_at=date(2027, 6, 10), source_id="terminal").state
    load_start_ev = record_cargo_milestone(
        state,
        milestone=DeliveryMilestoneType.LOADING_COMMENCEMENT,
        occurred_at=datetime(2027, 6, 10, 6, 0, tzinfo=UTC),
        location="TERMINAL_1",
        source_id="terminal",
        vessel_or_carrier="MT_SYNTH",
    )
    assert load_start_ev.payload["milestone"] == "loading_commencement"

    insp_ev = record_inspection(
        state,
        InspectionRecord("INSP.1", state.instrument_id, "SGS_SYNTH", date(2027, 6, 11), "TERMINAL_1", True),
        source_id="surveyor",
    )
    assay_ev = record_assay(
        state,
        AssayRecord("ASSAY.1", state.instrument_id, "LAB_SYNTH", date(2027, 6, 11), {"sulphur": Decimal("0.35")}),
        source_id="lab",
    )
    doc_ev = record_documentary_event(
        state,
        document_category=DocumentCategory.BILL_OF_LADING,
        document_id="BL-2027-99",
        occurred_at=date(2027, 6, 11),
        issuer_id="MASTER",
        source_id="shipping_agent",
    )
    assert insp_ev.payload["passed"] is True and assay_ev.payload["is_final"] is True and doc_ev.payload["evidence_reference"] == "BL-2027-99"

    tr_rec = DeliveryRecord(
        delivery_id="DEL.TR1",
        instrument_id=state.instrument_id,
        tranche_id="TR.1",
        quantity=Decimal("10000"),
        quantity_unit="bbl",
        accepted_quantity=Decimal("10000"),
        delivered_at=date(2027, 6, 11),
        delivery_location="TERMINAL_1",
        status=DeliveryLifecycleStatus.ACCEPTED,
        source_id="terminal",
    )
    state = record_tranche_delivery(state, tr_rec).state
    state = end_delivery(state, ended_at=date(2027, 6, 11), source_id="terminal").state

    # Quantity confirmation & Quality confirmation via Core QualitySpecification
    q_conf = confirm_delivered_quantity(
        state, confirmed_quantity=Decimal("10000"), quantity_unit="bbl", confirmed_at=date(2027, 6, 12), source_id="ops"
    )
    state = q_conf.state
    sulphur_spec = QualitySpecification(
        attribute_id="sulphur",
        measurement_unit="percent",
        target_value=Decimal("0.40"),
        maximum_value=Decimal("0.50"),
    )
    qual_conf = confirm_delivered_quality(
        state,
        grade_id="LIGHT_SWEET",
        confirmed_at=date(2027, 6, 12),
        source_id="lab",
        assay_values={"sulphur": Decimal("0.35")},
        specifications=(sulphur_spec,),
    )
    assert qual_conf.all_within_spec is True
    state = qual_conf.state

    # Risk transfer and Title transfer recorded separately
    state = record_risk_transfer(
        state,
        trigger=RiskTransferTrigger.FLANGE_PASSAGE,
        transferred_at=datetime(2027, 6, 10, 12, 0, tzinfo=UTC),
        from_party="SELLER",
        to_party="BUYER",
        source_id="terminal",
    ).state
    assert state.risk_transferred is True and state.title_transferred is False

    # Completion gated on title transfer fails until title transferred
    with pytest.raises(ValueError, match="title transfer"):
        complete_delivery(state, completed_at=date(2027, 6, 12), source_id="ops", require_title_transfer=True)

    state = record_title_transfer(
        state,
        trigger=TitleTransferTrigger.PAYMENT,
        transferred_at=date(2027, 6, 12),
        from_party="SELLER",
        to_party="BUYER",
        source_id="ops",
    ).state
    comp = complete_delivery(
        state,
        completed_at=date(2027, 6, 12),
        source_id="ops",
        require_quantity_confirmation=True,
        require_quality_confirmation=True,
        require_title_transfer=True,
    )
    assert comp.state.status is DeliveryLifecycleStatus.COMPLETED
    assert validate_delivery_state(comp.state).is_valid is True


def test_section_10_3_continuous_flows_dst_power_gas_and_entitlement_transfers() -> None:
    # Continuous power flow across Europe/London DST spring-forward day (23 hours!)
    dst_day = DeliveryPeriod(interval=DateRange(date(2027, 3, 28), date(2027, 3, 29)), timezone="Europe/London", commodity="POWER")
    flow = calculate_scheduled_flow_quantity(dst_day, rate=Decimal("10"), basis="hours", quantity_unit="MWh")
    assert flow.units_counted == Decimal("23") and flow.total_quantity == Decimal("230")

    pwr_state = DeliveryObligationState(
        obligation_id="OB.PWR.DST",
        instrument_id="COMMODEX:UK_PWR:20270328",
        contracted_quantity=Decimal("230"),
        quantity_unit="MWh",
        mode=DeliveryMode.CONTINUOUS,
        mechanism=PhysicalDeliveryMechanism.GRID_DELIVERY,
    )
    pwr_res = record_continuous_flow(
        pwr_state,
        delivery_id="FLOW.1",
        period=dst_day,
        metered_quantity=Decimal("230"),
        quantity_unit="MWh",
        delivery_location="UK_NBP_GRID",
        recorded_at=datetime(2027, 3, 29, 1, 0, tzinfo=UTC),
        source_id="tso_meter",
    )
    assert compute_delivery_progress(pwr_res.state).outstanding_quantity == Decimal("0")

    # Continuous gas days (30-day April)
    apr_gas = DeliveryPeriod(interval=DateRange(date(2027, 4, 1), date(2027, 5, 1)), timezone="UTC", commodity="NATURAL_GAS")
    gas_flow = calculate_scheduled_flow_quantity(apr_gas, rate=Decimal("1000"), basis="days", quantity_unit="MMBtu")
    assert gas_flow.units_counted == Decimal("30") and gas_flow.total_quantity == Decimal("30000")

    # Non-transport entitlement transfers: metals warrant + environmental registry surrender
    eua_state = DeliveryObligationState(
        obligation_id="OB.EUA.1",
        instrument_id="COMMODEX:EUA:2027",
        contracted_quantity=Decimal("1000"),
        quantity_unit="tonne",
        mode=DeliveryMode.ENTITLEMENT,
        mechanism=PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
    )
    ent_res = record_entitlement_transfer(
        eua_state,
        delivery_id="REG.1",
        transfer_kind=EntitlementTransferKind.REGISTRY_TRANSFER,
        quantity=Decimal("1000"),
        quantity_unit="tonne",
        registry_or_custodian="EU_UNION_REGISTRY",
        entitlement_reference="TX-EUETS-2027-001",
        transferred_at=datetime(2027, 4, 15, 10, 0, tzinfo=UTC),
        source_id="registry_confirm",
    )
    assert ent_res.state.entitlement_transferred is True
    assert compute_delivery_progress(ent_res.state).outstanding_quantity == Decimal("0")
