"""Contractual provisions and externally confirmed automatic triggers."""

from .types import TerminationEventKind as Kind, _apply


def early_termination(state, *, provision_reference, record_id, occurred_at, source_id):
    return _apply(state, Kind.EARLY, evidence_reference=provision_reference,
                  record_id=record_id, occurred_at=occurred_at, source_id=source_id)


def automatic_termination(state, *, condition_reference, condition_satisfied,
                          record_id, occurred_at, source_id):
    if condition_satisfied is not True:
        raise ValueError("Automatic termination requires a confirmed contractual trigger")
    return _apply(state, Kind.AUTOMATIC, evidence_reference=condition_reference,
                  record_id=record_id, occurred_at=occurred_at, source_id=source_id)
