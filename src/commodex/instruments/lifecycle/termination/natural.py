"""Confirm that the contractual end has been reached."""

from .types import TerminationEventKind as Kind, _apply


def natural_termination(state, *, record_id, occurred_at, source_id, evidence_reference=None):
    return _apply(state, Kind.NATURAL, record_id=record_id, occurred_at=occurred_at,
                  source_id=source_id, evidence_reference=evidence_reference)
