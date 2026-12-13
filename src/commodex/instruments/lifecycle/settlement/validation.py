"""Structural, audit-chain, and completion validation for settlement lifecycles (Section 14)."""

from __future__ import annotations

from .types import (
    SettlementElectionId,
    SettlementLifecycleStatus,
    SettlementMethod,
    SettlementRecordId,
    SettlementState,
)

__all__ = ("validate_settlement_state",)


def validate_settlement_state(state: SettlementState) -> None:
    """Validate unique record/election IDs, audit links, hybrid obligations, and completion integrity."""
    if not isinstance(state, SettlementState):
        raise TypeError("state must be a SettlementState")

    seen_recs: set[SettlementRecordId] = set()
    for rec in state.records:
        if rec.instrument_id != state.instrument_id:
            raise ValueError(f"Settlement record {str(rec.record_id)!r} instrument mismatch")
        if rec.record_id in seen_recs:
            raise ValueError(f"Duplicate settlement record_id {str(rec.record_id)!r}")
        if (
            rec.method is SettlementMethod.HYBRID
            and not rec.is_provisional
            and rec.status is not SettlementLifecycleStatus.REVERSED
            and (not rec.cash_obligations or not rec.physical_obligations)
        ):
            raise ValueError(
                f"Hybrid settlement record {str(rec.record_id)!r} must include both cash and physical obligations"
            )
        seen_recs.add(rec.record_id)

    for rec in state.records:
        if rec.supersedes_record_id is not None and rec.supersedes_record_id not in seen_recs:
            raise ValueError(
                f"Settlement record {str(rec.record_id)!r} supersedes unknown record "
                f"{str(rec.supersedes_record_id)!r}"
            )
        if rec.related_record_id is not None and rec.related_record_id not in seen_recs:
            raise ValueError(
                f"Settlement record {str(rec.record_id)!r} references unknown related record "
                f"{str(rec.related_record_id)!r}"
            )

    seen_elections: set[SettlementElectionId] = set()
    for elec in state.elections:
        if elec.instrument_id != state.instrument_id:
            raise ValueError(f"Settlement election {str(elec.election_id)!r} instrument mismatch")
        if elec.election_id in seen_elections:
            raise ValueError(f"Duplicate settlement election_id {str(elec.election_id)!r}")
        seen_elections.add(elec.election_id)

    if state.status is SettlementLifecycleStatus.COMPLETED:
        if any(r.status is SettlementLifecycleStatus.FAILED for r in state.active_records()):
            raise ValueError("SettlementState cannot be COMPLETED while a FAILED record remains active")
        if state.outstanding_obligations():
            raise ValueError("SettlementState cannot be COMPLETED while settlement obligations remain outstanding")
