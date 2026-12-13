"""Externally supplied physical flow observations, allocations, and final reconciliation (Section 11.1).

Physical metered quantities must always be externally supplied (never inferred
from nominated or scheduled quantities).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ....core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _temporal_point
from .types import (
    AllocationBasis,
    AllocationId,
    AllocationRecord,
    NominationActionResult,
    NominationEventKind,
    NominationState,
    PhysicalFlowObservation,
    QuantityStage,
    convert_nomination_quantity,
)

__all__ = (
    "record_physical_flow",
    "record_allocation",
    "allocate_pro_rata",
    "record_accepted_quantity",
    "record_settled_quantity",
    "reconcile_nomination_quantities",
)


def record_physical_flow(
    state: NominationState,
    *,
    observation_id: str,
    metered_quantity: Decimal | int,
    observed_at: date | datetime | UTCTimestamp,
    operator_id: str,
    source_id: str,
    quantity_unit: str | None = None,
    delivery_point: str | None = None,
    delivery_period: DateRange | DeliveryPeriod | None = None,
    is_provisional: bool = False,
    evidence_reference: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> NominationActionResult:
    """Record an externally supplied metered physical flow observation."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    obs_id = _text(observation_id, "observation_id")
    if any(o.observation_id == obs_id for o in state.flow_observations):
        raise ValueError(f"Duplicate flow observation_id {obs_id!r}")

    at = _temporal_point(observed_at, "observed_at")
    assert at is not None
    unit = state.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")
    metered_in_state = convert_nomination_quantity(metered_quantity, unit, state.quantity_unit)

    flow = PhysicalFlowObservation(
        observation_id=obs_id,
        instrument_id=state.instrument_id,
        metered_quantity=Decimal(metered_quantity)
        if isinstance(metered_quantity, int)
        else metered_quantity,
        quantity_unit=unit,
        observed_at=at,
        operator_id=operator_id,
        source_id=source_id,
        delivery_point=delivery_point or state.delivery_point,
        delivery_period=delivery_period or state.delivery_period,
        is_provisional=is_provisional,
        evidence_reference=evidence_reference,
        metadata=metadata or {},
    )

    assert state.quantities is not None
    new_ledger = state.quantities.with_stage(QuantityStage.METERED, metered_in_state)
    new_state = replace(
        state,
        quantities=new_ledger,
        flow_observations=(*state.flow_observations, flow),
    )

    obs = ObservedEvent(
        event_id=f"EVT:PHYS_FLOW:{obs_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.PARTIAL_DELIVERY
        if is_provisional
        else LifecycleEventType.DELIVERY_END,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=flow.source_id,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.PHYSICAL_FLOW.value,
            "observation_id": obs_id,
            "operator_id": flow.operator_id,
            "metered_quantity": str(metered_in_state),
            "quantity_unit": state.quantity_unit,
            "is_provisional": is_provisional,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())


def record_allocation(
    state: NominationState,
    *,
    allocation_id: AllocationId | str,
    party_id: str,
    allocated_quantity: Decimal | int,
    allocated_at: date | datetime | UTCTimestamp,
    operator_id: str,
    source_id: str,
    basis: AllocationBasis | str = AllocationBasis.OPERATOR_REPORTED,
    quantity_unit: str | None = None,
    delivery_point: str | None = None,
    delivery_period: DateRange | DeliveryPeriod | None = None,
    is_final: bool = False,
    supersedes_allocation_id: AllocationId | str | None = None,
    evidence_reference: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> NominationActionResult:
    """Record a quantity allocation attributed to a contractual party."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    aid = AllocationId(allocation_id)
    if any(a.allocation_id == aid for a in state.allocations):
        raise ValueError(f"Duplicate allocation_id {str(aid)!r}")

    sup_id: AllocationId | None = None
    if supersedes_allocation_id is not None:
        sup_id = AllocationId(supersedes_allocation_id)
        if not any(a.allocation_id == sup_id for a in state.allocations):
            raise KeyError(f"Unknown supersedes_allocation_id {str(sup_id)!r}")

    at = _temporal_point(allocated_at, "allocated_at")
    assert at is not None
    unit = state.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")

    record = AllocationRecord(
        allocation_id=aid,
        instrument_id=state.instrument_id,
        party_id=party_id,
        allocated_quantity=Decimal(allocated_quantity)
        if isinstance(allocated_quantity, int)
        else allocated_quantity,
        quantity_unit=unit,
        basis=AllocationBasis(basis),
        allocated_at=at,
        operator_id=operator_id,
        source_id=source_id,
        delivery_point=delivery_point or state.delivery_point,
        delivery_period=delivery_period or state.delivery_period,
        is_final=is_final,
        supersedes_allocation_id=sup_id,
        evidence_reference=evidence_reference,
        metadata=metadata or {},
    )

    new_allocs = (*state.allocations, record)
    superseded_ids = {
        a.supersedes_allocation_id for a in new_allocs if a.supersedes_allocation_id is not None
    }
    total_allocated = sum(
        (
            convert_nomination_quantity(a.allocated_quantity, a.quantity_unit, state.quantity_unit)
            for a in new_allocs
            if a.allocation_id not in superseded_ids
        ),
        Decimal("0"),
    )

    assert state.quantities is not None
    new_ledger = state.quantities.with_stage(QuantityStage.ALLOCATED, total_allocated)
    new_state = replace(state, quantities=new_ledger, allocations=new_allocs)

    obs = ObservedEvent(
        event_id=f"EVT:ALLOC:{aid}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=record.source_id,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.ALLOCATION.value,
            "allocation_id": str(aid),
            "party_id": record.party_id,
            "basis": record.basis.value,
            "allocated_quantity": str(record.allocated_quantity),
            "quantity_unit": record.quantity_unit,
            "cumulative_allocated_quantity": str(total_allocated),
            "state_quantity_unit": state.quantity_unit,
            "is_final": is_final,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())


def allocate_pro_rata(
    *,
    total_metered_quantity: Decimal | int,
    party_nominations: Mapping[str, Decimal | int],
) -> dict[str, Decimal]:
    """Deterministically allocate an externally supplied metered total pro-rata across parties."""
    if isinstance(total_metered_quantity, bool) or not isinstance(
        total_metered_quantity, (Decimal, int)
    ):
        raise TypeError("total_metered_quantity must be a Decimal or int")
    metered = (
        Decimal(total_metered_quantity)
        if isinstance(total_metered_quantity, int)
        else total_metered_quantity
    )
    if not metered.is_finite() or metered < 0:
        raise ValueError("total_metered_quantity must be finite and non-negative")
    if not isinstance(party_nominations, Mapping) or not party_nominations:
        raise ValueError("party_nominations must be a non-empty mapping")

    cleaned: dict[str, Decimal] = {}
    total_nom = Decimal("0")
    for party, qty in party_nominations.items():
        pid = _text(party, "party_id")
        if isinstance(qty, bool) or not isinstance(qty, (Decimal, int)):
            raise TypeError(f"Nomination for party {pid!r} must be a Decimal or int")
        d = Decimal(qty) if isinstance(qty, int) else qty
        if not d.is_finite() or d < 0:
            raise ValueError(f"Nomination for party {pid!r} must be finite and non-negative")
        cleaned[pid] = d
        total_nom += d

    if total_nom == 0:
        raise ValueError("Sum of party_nominations must be positive for pro-rata allocation")

    return {pid: (metered * nom) / total_nom for pid, nom in cleaned.items()}


def record_accepted_quantity(
    state: NominationState,
    *,
    accepted_quantity: Decimal | int,
    accepted_at: date | datetime | UTCTimestamp,
    source_id: str,
    quantity_unit: str | None = None,
    evidence_reference: str | None = None,
) -> NominationActionResult:
    """Explicitly record the contractually accepted physical quantity."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")
    at = _temporal_point(accepted_at, "accepted_at")
    assert at is not None
    src = _text(source_id, "source_id")
    unit = state.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")
    accepted_in_state = convert_nomination_quantity(accepted_quantity, unit, state.quantity_unit)

    assert state.quantities is not None
    new_ledger = state.quantities.with_stage(QuantityStage.ACCEPTED, accepted_in_state)
    new_state = replace(state, quantities=new_ledger)

    obs = ObservedEvent(
        event_id=f"EVT:NOM_ACC:{state.instrument_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
        status=LifecycleEventStatus.CONFIRMED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.RECONCILIATION.value,
            "stage": QuantityStage.ACCEPTED.value,
            "accepted_quantity": str(accepted_in_state),
            "quantity_unit": state.quantity_unit,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())


def record_settled_quantity(
    state: NominationState,
    *,
    settled_quantity: Decimal | int,
    settled_at: date | datetime | UTCTimestamp,
    source_id: str,
    quantity_unit: str | None = None,
    evidence_reference: str | None = None,
) -> NominationActionResult:
    """Explicitly record the final financially settled quantity."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")
    at = _temporal_point(settled_at, "settled_at")
    assert at is not None
    src = _text(source_id, "source_id")
    unit = state.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")
    settled_in_state = convert_nomination_quantity(settled_quantity, unit, state.quantity_unit)

    assert state.quantities is not None
    new_ledger = state.quantities.with_stage(QuantityStage.SETTLED, settled_in_state)
    new_state = replace(state, quantities=new_ledger)

    obs = ObservedEvent(
        event_id=f"EVT:NOM_SETT:{state.instrument_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.FINAL_SETTLEMENT,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.RECONCILIATION.value,
            "stage": QuantityStage.SETTLED.value,
            "settled_quantity": str(settled_in_state),
            "quantity_unit": state.quantity_unit,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())


def reconcile_nomination_quantities(
    state: NominationState,
    *,
    reconciled_at: date | datetime | UTCTimestamp,
    source_id: str,
    accepted_quantity: Decimal | int | None = None,
    settled_quantity: Decimal | int | None = None,
    quantity_unit: str | None = None,
    evidence_reference: str | None = None,
) -> NominationActionResult:
    """Perform final quantity reconciliation across all recorded nomination/delivery stages.

    Requires at least one externally supplied physical flow or allocation record
    (never reconciles solely from nominated quantities).
    """
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")
    if not state.flow_observations and not state.allocations:
        raise ValueError(
            "Cannot reconcile nomination quantities without externally supplied flow or allocation data"
        )

    at = _temporal_point(reconciled_at, "reconciled_at")
    assert at is not None
    src = _text(source_id, "source_id")
    unit = state.quantity_unit if quantity_unit is None else _text(quantity_unit, "quantity_unit")

    assert state.quantities is not None
    ledger = state.quantities
    if accepted_quantity is not None:
        ledger = ledger.with_stage(
            QuantityStage.ACCEPTED,
            convert_nomination_quantity(accepted_quantity, unit, state.quantity_unit),
        )
    if settled_quantity is not None:
        ledger = ledger.with_stage(
            QuantityStage.SETTLED,
            convert_nomination_quantity(settled_quantity, unit, state.quantity_unit),
        )

    new_state = replace(state, quantities=ledger, reconciled=True)
    summary = {stage.value: str(val) for stage, val in ledger.recorded_stages().items()}

    obs = ObservedEvent(
        event_id=f"EVT:NOM_RECON:{state.instrument_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.QUANTITY_RECONCILIATION,
        status=LifecycleEventStatus.COMPLETED,
        occurred_at=at,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "nomination_event_kind": NominationEventKind.RECONCILIATION.value,
            "quantity_unit": state.quantity_unit,
            "quantities": summary,
            "reconciled": True,
        },
    )
    return NominationActionResult(state=new_state, event=obs.to_lifecycle_event())
