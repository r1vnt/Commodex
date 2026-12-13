"""Reduce active contractual scope while retaining already accrued obligations."""

from .types import TerminationEventKind as Kind, _apply


def partial_termination(state, *, fraction, agreement_reference, record_id, occurred_at, source_id):
    """Terminate an exact fraction of the original contract, independently of earlier cuts."""
    return _apply(state, Kind.PARTIAL, fraction=fraction, evidence_reference=agreement_reference,
                  record_id=record_id, occurred_at=occurred_at, source_id=source_id)
