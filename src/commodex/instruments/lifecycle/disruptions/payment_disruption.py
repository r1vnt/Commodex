"""Record failure evidence without crediting a payment."""

from ....core.conventions.settlement.exceptions_policy import (
    DisruptionResponseAction as Action, SettlementDisruptionType as Kind,
)
from ..payments.payment_failure import record_payment_failure
from .types import DisruptionCase
from .validation import require_scope


def apply_payment_failure(case: DisruptionCase, state, *, obligation_id: str):
    require_scope(case, state.instrument_id, Kind.FAILED_PAYMENT)
    if (case.outcome.action_applied != Action.RECORD_FAILURE_STATUS
            or obligation_id not in case.outcome.affected_obligation_ids
            or state.schedule(obligation_id).obligation.contract_id != case.facts.contract_id):
        raise ValueError("Failure recording not authorised for this obligation")
    if not state.reconcile().balance(obligation_id).outstanding:
        raise ValueError("No outstanding payment to fail")
    return record_payment_failure(
        state, obligation_id=obligation_id, record_id=case.facts.event_id,
        occurred_at=case.facts.occurred_on, reason=case.facts.reason,
        source_id=case.source_id, evidence_reference=case.evidence_reference,
    )
