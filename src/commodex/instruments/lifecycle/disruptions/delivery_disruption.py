"""Keep interrupted delivery separate from a final contractual shortfall."""

from dataclasses import replace

from ....core.conventions.settlement.exceptions_policy import (
    DisruptionResponseAction as Action, SettlementDisruptionType as Kind,
)
from ..delivery.base import DeliveryActionResult, compute_delivery_progress
from ..delivery.partial_delivery import record_partial_delivery
from ..delivery.types import DeliveryLifecycleStatus, DeliveryObligationState, DeliveryRecord
from ..enums import LifecycleEventStatus
from ..types import LifecycleEvent
from .types import DisruptionCase
from .validation import require_scope


def apply_delivery_disruption(case: DisruptionCase, state: DeliveryObligationState,
                              *, partial: DeliveryRecord | None = None) -> DeliveryActionResult:
    require_scope(case, state.instrument_id, Kind.FAILED_DELIVERY)
    if (case.outcome.action_applied != Action.RECORD_FAILURE_STATUS
            or state.obligation_id not in case.outcome.affected_obligation_ids
            or state.status in (DeliveryLifecycleStatus.COMPLETED, DeliveryLifecycleStatus.CANCELLED)):
        raise ValueError("Expected an affected open delivery obligation and failure policy")
    evidence = {**case.audit_payload(), "obligation_id": state.obligation_id,
                "reason": case.facts.reason}
    if partial is not None:
        result = record_partial_delivery(state, partial)
        delivered = compute_delivery_progress(result.state).cumulative_delivered
        if delivered >= state.contracted_quantity:
            raise ValueError("Reported partial delivery would fulfil or exceed the obligation")
        if case.facts.delivered_quantity is not None and (
            case.facts.quantity_unit != state.quantity_unit or case.facts.delivered_quantity != delivered
        ):
            raise ValueError("Delivery record conflicts with the reported cumulative quantity")
        payload = {**result.event.payload, "disruption_evidence": evidence}
        return replace(result, event=replace(result.event, payload=payload))
    event = LifecycleEvent(
        event_id=case.facts.event_id, instrument_id=case.instrument_id,
        event_type="delivery_interruption", status=LifecycleEventStatus.DEFERRED,
        occurred_at=case.facts.occurred_on, payload=evidence,
    )
    return DeliveryActionResult(state=state, event=event)
