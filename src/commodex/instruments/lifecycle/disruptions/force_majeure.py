"""Capture a reported contractual status without inferring relief or default."""

from ....core.conventions.settlement.exceptions_policy import SettlementDisruptionType as Kind
from ..enums import LifecycleEventStatus
from ..types import LifecycleEvent
from .types import DisruptionCase


def record_force_majeure(case: DisruptionCase) -> LifecycleEvent:
    if case.facts.disruption != Kind.FORCE_MAJEURE:
        raise ValueError("Expected a force majeure report")
    return LifecycleEvent(
        event_id=case.facts.event_id, instrument_id=case.instrument_id,
        event_type="force_majeure", status=LifecycleEventStatus.OCCURRED,
        occurred_at=case.facts.occurred_on,
        payload={**case.audit_payload(), "contractual_status": case.contractual_status,
                 "reason": case.facts.reason},
    )
