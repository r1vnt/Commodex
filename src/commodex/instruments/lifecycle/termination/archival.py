"""Archive a completed contract while preserving its evidence."""

from .types import TerminationEventKind as Kind, _apply


def archive_contract(state, *, record_id, occurred_at, source_id, evidence_reference=None):
    return _apply(state, Kind.ARCHIVAL, record_id=record_id, occurred_at=occurred_at,
                  source_id=source_id, evidence_reference=evidence_reference)
