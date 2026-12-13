"""Record an externally supplied bilateral agreement."""

from .types import TerminationEventKind as Kind, _apply


def mutual_termination(state, *, record_id, occurred_at, source_id, agreement_reference):
    return _apply(state, Kind.MUTUAL, record_id=record_id, occurred_at=occurred_at,
                  source_id=source_id, evidence_reference=agreement_reference)
