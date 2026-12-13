"""Withdraw a contract under an identified cancellation rule."""

from .types import TerminationEventKind as Kind, _apply


def cancel_contract(state, *, record_id, occurred_at, source_id, rule_reference):
    return _apply(state, Kind.CANCELLATION, record_id=record_id, occurred_at=occurred_at,
                  source_id=source_id, evidence_reference=rule_reference)
