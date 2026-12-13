"""Bind a Core decision to externally reported facts and a lifecycle scope."""

from dataclasses import dataclass, field

from ....core.conventions.settlement.exceptions_policy import (
    DisruptionEvent, DisruptionOutcome, SettlementExceptionsPolicy, apply_exceptions_policy,
)
from ...specifications.identifiers import InstrumentId, _text
from ..types import LifecycleEventId


@dataclass(frozen=True, slots=True, kw_only=True)
class DisruptionCase:
    instrument_id: InstrumentId
    facts: DisruptionEvent
    policy: SettlementExceptionsPolicy
    source_id: str
    evidence_reference: str
    affected_event_ids: tuple[LifecycleEventId, ...] = ()
    benchmark_id: str | None = None
    contractual_status: str | None = None
    permanent: bool = False
    outcome: DisruptionOutcome = field(init=False)

    def __post_init__(self):
        from .validation import validate_disruption

        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        for key in ("source_id", "evidence_reference", "benchmark_id", "contractual_status"):
            value = getattr(self, key)
            if key in ("source_id", "evidence_reference") or value is not None:
                object.__setattr__(self, key, _text(value, key))
        if isinstance(self.affected_event_ids, str):
            raise TypeError("Expected a collection of affected event IDs")
        ids = tuple(LifecycleEventId(i) for i in self.affected_event_ids)
        object.__setattr__(self, "affected_event_ids", ids)
        validate_disruption(self)
        object.__setattr__(self, "outcome", apply_exceptions_policy(self.policy, self.facts))

    def audit_payload(self):
        return {
            "disruption_id": self.facts.event_id, "contract_id": self.facts.contract_id,
            "disruption": self.facts.disruption.value, "source_id": self.source_id,
            "evidence_reference": self.evidence_reference, "policy_id": self.policy.policy_id,
            "policy_version": self.policy.version, "action": self.outcome.action_applied.value,
            "affected_event_ids": self.affected_event_ids,
            "affected_obligation_ids": self.outcome.affected_obligation_ids,
        }
