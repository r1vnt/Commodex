"""Tests for Section 11 — Nominations lifecycle (commodex.instruments.lifecycle.nominations)."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from commodex.core.calendar.types import DateRange, UTCTimestamp
from commodex.core.conventions.delivery import (
    DeliveryNominationConvention,
    ImbalanceConvention,
    ImbalanceTreatment,
    PartyRole,
)
from commodex.instruments.lifecycle.enums import LifecycleEventStatus, LifecycleEventType
from commodex.instruments.lifecycle.nominations import (
    AllocationBasis,
    GateClosureSpec,
    GateClosureStatus,
    ImbalanceBasis,
    NominationEventKind,
    NominationKind,
    NominationRecord,
    NominationState,
    NominationStatus,
    NominationWindowSpec,
    QuantityStage,
    allocate_pro_rata,
    cancel_nomination,
    close_gate,
    confirm_nomination,
    evaluate_nomination_imbalance,
    get_nomination_revision_chain,
    get_nomination_window,
    grant_emergency_gate_override,
    is_gate_closed,
    is_nomination_deadline_passed,
    is_nomination_window_open,
    open_nomination_window,
    reconcile_nomination_quantities,
    record_accepted_quantity,
    record_allocation,
    record_imbalance_event,
    record_physical_flow,
    record_scheduled_quantity,
    record_settled_quantity,
    reject_nomination,
    resolve_nomination_deadline,
    resolve_renomination_deadline,
    revise_nomination,
    schedule_nomination_deadline_event,
    submit_initial_nomination,
    submit_renomination,
    validate_nomination_state,
)


def test_section_11_1_full_nomination_lifecycle_and_eight_distinct_quantities() -> None:
    """Exercise all 10 nomination lifecycle events and verify all 8 quantity stages remain distinct."""
    conv = DeliveryNominationConvention(
        notice_days=1,
        nominating_party=PartyRole.SELLER,
        calendar_id="GAS.EU.TTF",
        cutoff_time=time(14, 0),
        timezone="Europe/Amsterdam",
        allow_renomination=True,
        renomination_notice_hours=2,
        matching_required=True,
    )
    imb_conv = ImbalanceConvention(
        under_delivery_treatment=ImbalanceTreatment.CASH_OUT,
        over_delivery_treatment=ImbalanceTreatment.CASH_OUT,
        deadband_fraction=Decimal("0.01"),  # 1% deadband
        imbalance_price_reference="GAS.TTF.IMBALANCE.IDX",
    )

    delivery_day = date(2027, 1, 15)
    window = NominationWindowSpec(
        window_id="WIN.TTF.20270115",
        instrument_id="SYNTH.GAS.TTF.DA.20270115",
        start_at=UTCTimestamp(datetime(2027, 1, 14, 6, 0, tzinfo=timezone.utc)),
        end_at=UTCTimestamp(datetime(2027, 1, 14, 13, 0, tzinfo=timezone.utc)),
        delivery_point="TTF_VTP",
        convention=conv,
    )
    assert get_nomination_window(window).window_id == "WIN.TTF.20270115"
    assert is_nomination_window_open(
        window, UTCTimestamp(datetime(2027, 1, 14, 10, 0, tzinfo=timezone.utc))
    )
    assert not is_nomination_window_open(
        window, UTCTimestamp(datetime(2027, 1, 14, 14, 0, tzinfo=timezone.utc))
    )

    # 1. Nomination window opens + deadline resolution
    open_ev = open_nomination_window(
        window, opened_at=UTCTimestamp(datetime(2027, 1, 14, 6, 0, tzinfo=timezone.utc))
    )
    assert open_ev.event_type is LifecycleEventType.NOMINATION_OPEN
    assert open_ev.payload["nomination_event_kind"] == NominationEventKind.NOMINATION_WINDOW_OPEN.value

    dl = resolve_nomination_deadline(conv, delivery_start_date=delivery_day)
    # 14:00 Europe/Amsterdam in January (CET = UTC+1) == 13:00 UTC on 2027-01-14
    assert dl.deadline_at == UTCTimestamp(datetime(2027, 1, 14, 13, 0, tzinfo=timezone.utc))
    assert not is_nomination_deadline_passed(
        dl, UTCTimestamp(datetime(2027, 1, 14, 12, 30, tzinfo=timezone.utc))
    )
    assert is_nomination_deadline_passed(
        dl, UTCTimestamp(datetime(2027, 1, 14, 13, 1, tzinfo=timezone.utc))
    )
    dl_ev = schedule_nomination_deadline_event("SYNTH.GAS.TTF.DA.20270115", dl)
    assert dl_ev.event_type is LifecycleEventType.NOMINATION_DEADLINE

    # Renomination lead-time cutoff (2 hours prior to 06:00 CET gas day start)
    gas_day_start = UTCTimestamp(datetime(2027, 1, 15, 6, 0, tzinfo=ZoneInfo("Europe/Amsterdam")))
    renom_dl = resolve_renomination_deadline(conv, delivery_start_at=gas_day_start)
    assert renom_dl.deadline_at == UTCTimestamp(datetime(2027, 1, 15, 3, 0, tzinfo=timezone.utc))

    gate = GateClosureSpec(
        gate_closure_id="GATE.TTF.20270115",
        instrument_id="SYNTH.GAS.TTF.DA.20270115",
        closes_at=UTCTimestamp(datetime(2027, 1, 15, 3, 0, tzinfo=timezone.utc)),
        delivery_point="TTF_VTP",
        timezone="Europe/Amsterdam",
        allow_emergency_renomination=True,
    )

    # Contracted quantity = 1000 MWh
    state = NominationState(
        instrument_id="SYNTH.GAS.TTF.DA.20270115",
        quantity_unit="MWh",
        contracted_quantity=Decimal("1000"),
        delivery_point="TTF_VTP",
        delivery_period=DateRange(delivery_day, delivery_day),
        convention=conv,
        imbalance_convention=imb_conv,
    )
    assert state.quantities is not None
    assert state.quantities.contracted_quantity == Decimal("1000")
    assert state.quantities.nominated_quantity is None

    # 2. Initial nomination = 980 MWh (never sets confirmed/scheduled/metered/etc.)
    r_init = submit_initial_nomination(
        state,
        nomination_id="NOM.001",
        nominating_party_id="SHIPPER_A",
        counterparty_id="SHIPPER_B",
        nominated_quantity=Decimal("980"),
        submitted_at=UTCTimestamp(datetime(2027, 1, 14, 10, 0, tzinfo=timezone.utc)),
        window_spec=window,
        deadline=dl,
        gate_spec=gate,
    )
    state = r_init.state
    assert r_init.event.payload["nomination_event_kind"] == NominationEventKind.INITIAL_NOMINATION.value
    assert state.quantities.nominated_quantity == Decimal("980")
    assert state.quantities.confirmed_quantity is None
    assert state.quantities.scheduled_quantity is None
    assert state.quantities.metered_quantity is None
    assert state.quantities.allocated_quantity is None

    # Imbalance evaluation MUST fail before external physical flow / allocation is supplied
    with pytest.raises(ValueError, match="has not been externally supplied"):
        evaluate_nomination_imbalance(state, basis=ImbalanceBasis.METERED_VS_NOMINATED)
    with pytest.raises(ValueError, match="externally supplied flow or allocation"):
        reconcile_nomination_quantities(
            state,
            reconciled_at=UTCTimestamp(datetime(2027, 1, 16, 12, 0, tzinfo=timezone.utc)),
            source_id="tso",
        )

    # 3. Renomination = 960 MWh (supersedes NOM.001) + revision = 950 MWh
    r_renom = submit_renomination(
        state,
        nomination_id="NOM.002",
        nominating_party_id="SHIPPER_A",
        nominated_quantity=Decimal("960"),
        submitted_at=UTCTimestamp(datetime(2027, 1, 14, 16, 0, tzinfo=timezone.utc)),
        deadline=renom_dl,
        gate_spec=gate,
        reason="Intraday demand update",
    )
    state = r_renom.state
    assert r_renom.event.payload["nomination_event_kind"] == NominationEventKind.RENOMINATION.value
    assert state.get_nomination("NOM.001").status is NominationStatus.SUPERSEDED  # type: ignore[union-attr]

    r_rev = revise_nomination(
        state,
        nomination_id="NOM.003",
        supersedes_nomination_id="NOM.002",
        nominated_quantity=Decimal("950"),
        revised_at=UTCTimestamp(datetime(2027, 1, 14, 18, 0, tzinfo=timezone.utc)),
        reason="Counterparty matching alignment",
        source_id="ops_desk",
        gate_spec=gate,
    )
    state = r_rev.state
    chain = get_nomination_revision_chain(state, "NOM.003")
    assert [str(r.nomination_id) for r in chain] == ["NOM.001", "NOM.002", "NOM.003"]
    assert [r.kind for r in chain] == [
        NominationKind.INITIAL,
        NominationKind.RENOMINATION,
        NominationKind.REVISION,
    ]
    assert [r.revision_number for r in chain] == [1, 2, 3]

    # 4. Nomination confirmation (partial TSO confirmation = 920 MWh) & independent scheduled = 910 MWh
    with pytest.raises(ValueError, match="matching failed"):
        confirm_nomination(
            state,
            nomination_id="NOM.003",
            confirmed_quantity=Decimal("920"),
            confirmed_at=UTCTimestamp(datetime(2027, 1, 14, 19, 0, tzinfo=timezone.utc)),
            source_id="tso_gts",
            matched=False,
        )

    r_conf = confirm_nomination(
        state,
        nomination_id="NOM.003",
        confirmed_quantity=Decimal("920"),
        confirmed_at=UTCTimestamp(datetime(2027, 1, 14, 19, 5, tzinfo=timezone.utc)),
        source_id="tso_gts",
        matched=True,
    )
    state = r_conf.state
    assert r_conf.event.payload["nomination_event_kind"] == NominationEventKind.NOMINATION_CONFIRMATION.value
    assert state.get_nomination("NOM.003").status is NominationStatus.PARTIALLY_CONFIRMED  # type: ignore[union-attr]
    assert state.quantities.confirmed_quantity == Decimal("920")
    assert state.quantities.scheduled_quantity is None

    r_sched = record_scheduled_quantity(
        state,
        nomination_id="NOM.003",
        scheduled_quantity=Decimal("910"),
        scheduled_at=UTCTimestamp(datetime(2027, 1, 14, 20, 0, tzinfo=timezone.utc)),
        source_id="tso_gts",
    )
    state = r_sched.state
    assert state.quantities.scheduled_quantity == Decimal("910")

    # 5. Gate closure locks further ordinary renominations
    r_gate = close_gate(
        state,
        closed_at=UTCTimestamp(datetime(2027, 1, 15, 3, 0, tzinfo=timezone.utc)),
        gate_spec=gate,
        source_id="tso_gts",
    )
    state = r_gate.state
    assert is_gate_closed(state)
    assert state.get_nomination("NOM.003").status is NominationStatus.LOCKED  # type: ignore[union-attr]
    assert r_gate.event.payload["nomination_event_kind"] == NominationEventKind.GATE_CLOSURE.value

    with pytest.raises(ValueError, match="gate is closed"):
        submit_renomination(
            state,
            nomination_id="NOM.004",
            nominating_party_id="SHIPPER_A",
            nominated_quantity=Decimal("900"),
            submitted_at=UTCTimestamp(datetime(2027, 1, 15, 3, 15, tzinfo=timezone.utc)),
            gate_spec=gate,
        )

    # 6. Physical flow observation supplied externally in kWh (Core Units converts 895,000 kWh -> 895 MWh)
    r_flow = record_physical_flow(
        state,
        observation_id="METER.20270115.FINAL",
        metered_quantity=Decimal("895000"),
        quantity_unit="kWh",
        observed_at=UTCTimestamp(datetime(2027, 1, 16, 6, 0, tzinfo=timezone.utc)),
        operator_id="TSO_GTS",
        source_id="tso_metering_feed",
        evidence_reference="GTS-MTR-8821",
    )
    state = r_flow.state
    assert r_flow.event.payload["nomination_event_kind"] == NominationEventKind.PHYSICAL_FLOW.value
    assert state.quantities.metered_quantity == Decimal("895")

    # 7. Allocation attributed to contractual party = 890 MWh
    r_alloc = record_allocation(
        state,
        allocation_id="ALLOC.001",
        party_id="SHIPPER_A",
        allocated_quantity=Decimal("890"),
        allocated_at=UTCTimestamp(datetime(2027, 1, 16, 8, 0, tzinfo=timezone.utc)),
        operator_id="TSO_GTS",
        source_id="tso_alloc_feed",
        basis=AllocationBasis.PRO_RATA,
        is_final=True,
    )
    state = r_alloc.state
    assert r_alloc.event.payload["nomination_event_kind"] == NominationEventKind.ALLOCATION.value
    assert state.quantities.allocated_quantity == Decimal("890")

    # 8. Imbalance evaluation: allocated (890) vs scheduled (910) -> -20 MWh (outside 1% deadband -> CASH_OUT)
    r_imb_action, imb = record_imbalance_event(
        state,
        basis=ImbalanceBasis.ALLOCATED_VS_SCHEDULED,
        evaluated_at=UTCTimestamp(datetime(2027, 1, 16, 9, 0, tzinfo=timezone.utc)),
        source_id="imbalance_calc",
    )
    assert r_imb_action.event.payload["nomination_event_kind"] == NominationEventKind.IMBALANCE.value
    assert imb.imbalance_quantity == Decimal("-20")
    assert imb.direction == "under_delivery"
    assert imb.core_evaluation is not None
    assert imb.core_evaluation.within_deadband is False
    assert imb.core_evaluation.applicable_treatment is ImbalanceTreatment.CASH_OUT

    # 9. Accepted = 885 MWh, Settled = 880 MWh, Final reconciliation
    state = record_accepted_quantity(
        state,
        accepted_quantity=Decimal("885"),
        accepted_at=UTCTimestamp(datetime(2027, 1, 16, 10, 0, tzinfo=timezone.utc)),
        source_id="buyer_ops",
    ).state
    state = record_settled_quantity(
        state,
        settled_quantity=Decimal("880"),
        settled_at=UTCTimestamp(datetime(2027, 1, 16, 11, 0, tzinfo=timezone.utc)),
        source_id="settlement_ops",
    ).state

    r_recon = reconcile_nomination_quantities(
        state,
        reconciled_at=UTCTimestamp(datetime(2027, 1, 16, 12, 0, tzinfo=timezone.utc)),
        source_id="reconciliation_desk",
    )
    state = r_recon.state
    assert state.reconciled is True
    assert r_recon.event.payload["nomination_event_kind"] == NominationEventKind.RECONCILIATION.value

    # Verify all 8 quantity stages are explicitly stored and distinct
    expected = {
        QuantityStage.CONTRACTED: Decimal("1000"),
        QuantityStage.NOMINATED: Decimal("950"),
        QuantityStage.CONFIRMED: Decimal("920"),
        QuantityStage.SCHEDULED: Decimal("910"),
        QuantityStage.METERED: Decimal("895"),
        QuantityStage.ALLOCATED: Decimal("890"),
        QuantityStage.ACCEPTED: Decimal("885"),
        QuantityStage.SETTLED: Decimal("880"),
    }
    assert state.quantities.recorded_stages() == expected
    assert len(set(expected.values())) == 8
    validate_nomination_state(state)


def test_rejection_cancellation_emergency_override_pro_rata_and_validation() -> None:
    """Verify rejection, cancellation, emergency override, pro-rata helper, and validation guards."""
    no_renom_conv = DeliveryNominationConvention(notice_days=1, allow_renomination=False)
    state = NominationState(
        instrument_id="SYNTH.PWR.DE.H12",
        quantity_unit="MWh",
        contracted_quantity=Decimal("500"),
        convention=no_renom_conv,
    )

    # Submit and reject
    state = submit_initial_nomination(
        state,
        nomination_id="NOM.R1",
        nominating_party_id="GEN_1",
        nominated_quantity=Decimal("500"),
        submitted_at=date(2027, 2, 10),
    ).state

    # Convention forbids renomination
    with pytest.raises(ValueError, match="Renomination is not permitted"):
        submit_renomination(
            state,
            nomination_id="NOM.R2",
            nominating_party_id="GEN_1",
            nominated_quantity=Decimal("450"),
            submitted_at=date(2027, 2, 10),
        )

    rej = reject_nomination(
        state,
        nomination_id="NOM.R1",
        rejected_at=date(2027, 2, 10),
        reason="Exceeds transmission capacity",
        source_id="tso",
    )
    state = rej.state
    assert rej.event.status is LifecycleEventStatus.FAILED
    assert rej.event.payload["nomination_event_kind"] == NominationEventKind.NOMINATION_REJECTION.value
    assert state.active_nomination() is None

    # New initial nomination allowed once prior was rejected, then cancelled
    state = submit_initial_nomination(
        state,
        nomination_id="NOM.R2",
        nominating_party_id="GEN_1",
        nominated_quantity=Decimal("400"),
        submitted_at=date(2027, 2, 10),
    ).state
    canc = cancel_nomination(
        state,
        nomination_id="NOM.R2",
        cancelled_at=date(2027, 2, 10),
        reason="Plant outage",
        source_id="gen_desk",
    )
    state = canc.state
    assert canc.event.status is LifecycleEventStatus.CANCELLED
    assert state.quantities is not None
    assert state.quantities.nominated_quantity is None

    # Gate closure + explicit emergency override
    state = submit_initial_nomination(
        state,
        nomination_id="NOM.R3",
        nominating_party_id="GEN_1",
        nominated_quantity=Decimal("300"),
        submitted_at=date(2027, 2, 10),
    ).state
    state = close_gate(state, closed_at=date(2027, 2, 10), source_id="tso").state
    state = grant_emergency_gate_override(
        state,
        granted_at=date(2027, 2, 10),
        reason="TSO redispatch directive",
        source_id="tso_control",
    ).state
    assert state.gate_status is GateClosureStatus.EMERGENCY_OVERRIDE
    state = submit_renomination(
        state,
        nomination_id="NOM.R4",
        nominating_party_id="GEN_1",
        nominated_quantity=Decimal("250"),
        submitted_at=date(2027, 2, 10),
        is_emergency=True,
        reason="Redispatch curtailment",
    ).state
    assert state.quantities.nominated_quantity == Decimal("250")
    validate_nomination_state(state)

    # Pro-rata allocation helper preserves exact Decimal sum
    alloc = allocate_pro_rata(
        total_metered_quantity=Decimal("900"),
        party_nominations={"PARTY_A": Decimal("600"), "PARTY_B": Decimal("300")},
    )
    assert alloc == {"PARTY_A": Decimal("600"), "PARTY_B": Decimal("300")}

    # Validation catches bad reconciled flag without external observations
    bad_state = NominationState(
        instrument_id="SYNTH.PWR.DE.H12",
        quantity_unit="MWh",
        reconciled=True,
    )
    with pytest.raises(ValueError, match="without externally supplied flow or allocation"):
        validate_nomination_state(bad_state)

    # Validation catches dimensionally incompatible units
    bad_unit_rec = NominationRecord(
        nomination_id="NOM.BAD",
        instrument_id="SYNTH.PWR.DE.H12",
        kind=NominationKind.INITIAL,
        status=NominationStatus.SUBMITTED,
        nominating_party_id="GEN_1",
        nominated_quantity=Decimal("10"),
        quantity_unit="bbl",
        submitted_at=date(2027, 2, 10),
    )
    bad_unit_state = NominationState(
        instrument_id="SYNTH.PWR.DE.H12",
        quantity_unit="MWh",
        nominations=(bad_unit_rec,),
    )
    with pytest.raises(Exception):
        validate_nomination_state(bad_unit_state)
