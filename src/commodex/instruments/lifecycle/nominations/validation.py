"""Structural, dimensional, and audit-chain validation for nominations (Section 11)."""

from __future__ import annotations

from decimal import Decimal

from .types import (
    AllocationId,
    GateClosureStatus,
    NominationId,
    NominationRecord,
    NominationState,
    NominationStatus,
    convert_nomination_quantity,
)

__all__ = (
    "validate_nomination_record",
    "validate_nomination_state",
)


def validate_nomination_record(record: NominationRecord) -> None:
    """Validate structural and quantity invariants of a single :class:`NominationRecord`."""
    if not isinstance(record, NominationRecord):
        raise TypeError("record must be a NominationRecord")
    if record.confirmed_quantity is not None and record.confirmed_quantity > record.nominated_quantity:
        raise ValueError(
            f"Nomination {str(record.nomination_id)!r}: confirmed_quantity cannot exceed nominated_quantity"
        )
    if record.status is NominationStatus.CONFIRMED and record.confirmed_quantity is None:
        raise ValueError(
            f"Nomination {str(record.nomination_id)!r} is CONFIRMED but has no confirmed_quantity"
        )
    if record.supersedes_nomination_id is not None and record.revision_number < 2:
        raise ValueError(
            f"Superseding nomination {str(record.nomination_id)!r} must have revision_number >= 2"
        )


def validate_nomination_state(state: NominationState) -> None:
    """Validate full nomination lifecycle state integrity, unit compatibility, and supersession chains."""
    if not isinstance(state, NominationState):
        raise TypeError("state must be a NominationState")

    seen_noms: dict[NominationId, NominationRecord] = {}
    for rec in state.nominations:
        validate_nomination_record(rec)
        if rec.instrument_id != state.instrument_id:
            raise ValueError(
                f"Nomination {str(rec.nomination_id)!r} belongs to instrument "
                f"{str(rec.instrument_id)!r}, expected {str(state.instrument_id)!r}"
            )
        if rec.nomination_id in seen_noms:
            raise ValueError(f"Duplicate nomination_id {str(rec.nomination_id)!r}")
        # Verify dimensional unit compatibility via Core Units
        convert_nomination_quantity(Decimal("1"), rec.quantity_unit, state.quantity_unit)
        seen_noms[rec.nomination_id] = rec

    for rec in state.nominations:
        if rec.supersedes_nomination_id is not None:
            prior = seen_noms.get(rec.supersedes_nomination_id)
            if prior is None:
                raise ValueError(
                    f"Nomination {str(rec.nomination_id)!r} supersedes unknown nomination "
                    f"{str(rec.supersedes_nomination_id)!r}"
                )
            if rec.revision_number <= prior.revision_number:
                raise ValueError(
                    f"Nomination {str(rec.nomination_id)!r} revision_number ({rec.revision_number}) "
                    f"must exceed superseded nomination ({prior.revision_number})"
                )

    seen_flows: set[str] = set()
    for flow in state.flow_observations:
        if flow.instrument_id != state.instrument_id:
            raise ValueError(
                f"Flow observation {flow.observation_id!r} instrument mismatch"
            )
        if flow.observation_id in seen_flows:
            raise ValueError(f"Duplicate flow observation_id {flow.observation_id!r}")
        convert_nomination_quantity(Decimal("1"), flow.quantity_unit, state.quantity_unit)
        seen_flows.add(flow.observation_id)

    seen_allocs: set[AllocationId] = set()
    for alloc in state.allocations:
        if alloc.instrument_id != state.instrument_id:
            raise ValueError(
                f"Allocation {str(alloc.allocation_id)!r} instrument mismatch"
            )
        if alloc.allocation_id in seen_allocs:
            raise ValueError(f"Duplicate allocation_id {str(alloc.allocation_id)!r}")
        convert_nomination_quantity(Decimal("1"), alloc.quantity_unit, state.quantity_unit)
        seen_allocs.add(alloc.allocation_id)

    for alloc in state.allocations:
        if alloc.supersedes_allocation_id is not None and alloc.supersedes_allocation_id not in seen_allocs:
            raise ValueError(
                f"Allocation {str(alloc.allocation_id)!r} supersedes unknown allocation "
                f"{str(alloc.supersedes_allocation_id)!r}"
            )

    if state.gate_status is GateClosureStatus.CLOSED and state.gate_closed_at is None:
        raise ValueError("CLOSED gate status requires gate_closed_at timestamp/date")

    if state.reconciled and not state.flow_observations and not state.allocations:
        raise ValueError(
            "NominationState cannot be marked reconciled without externally supplied flow or allocation records"
        )
