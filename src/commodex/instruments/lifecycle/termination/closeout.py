"""Externally determined close-out results. No valuation or implicit netting."""

from .types import TerminationEventKind as Kind, _apply


def record_close_out(state, *, crystallised_obligations, close_out_reference,
                     replaced_obligation_ids=(), record_id, occurred_at, source_id):
    """Keep all outstanding items except those explicitly replaced by the supplied outcome."""
    return _apply(state, Kind.CLOSE_OUT, crystallised_obligations=crystallised_obligations,
                  obligation_ids=replaced_obligation_ids, evidence_reference=close_out_reference,
                  record_id=record_id, occurred_at=occurred_at, source_id=source_id)


def record_replacement(state, *, replacement_contract_id, agreement_reference,
                       record_id, occurred_at, source_id):
    """Link to a successor without transferring or releasing existing obligations."""
    return _apply(state, Kind.REPLACEMENT, replacement_contract_id=replacement_contract_id,
                  evidence_reference=agreement_reference, record_id=record_id,
                  occurred_at=occurred_at, source_id=source_id)
