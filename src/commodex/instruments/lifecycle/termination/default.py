"""Record an externally established outcome. Payment failures never trigger this transition."""

from .types import TerminationEventKind as Kind, _apply


def record_default_termination(state, *, record_id, occurred_at, source_id, default_outcome_reference):
    return _apply(state, Kind.DEFAULT, record_id=record_id, occurred_at=occurred_at,
                  source_id=source_id, evidence_reference=default_outcome_reference)
