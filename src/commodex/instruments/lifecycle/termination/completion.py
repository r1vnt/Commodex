"""Explicit operational completion once outstanding obligations have been discharged."""

from .types import TerminationEventKind as Kind, TerminationStatus, _apply


def can_complete(state) -> bool:
    if state.status != TerminationStatus.TERMINATED:
        return False
    if state.linked_obligations is None:
        return not state.residual_obligations
    resolved = {link.obligation_id: link.obligation for link in state.linked_obligations
                if link.status.resolved}
    return len(resolved) == len(state.linked_obligations.obligations) and all(
        resolved.get(item.obligation_id) == item for item in state.residual_obligations
    )


def complete_contract(state, *, record_id, occurred_at, source_id, evidence_reference=None):
    return _apply(state, Kind.COMPLETION, record_id=record_id, occurred_at=occurred_at,
                  source_id=source_id, evidence_reference=evidence_reference)
