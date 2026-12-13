"""Defer explicitly identified events pending new instructions."""

from ....core.conventions.settlement.exceptions_policy import (
    DisruptionResponseAction as Action, SettlementDisruptionType as Kind,
)
from ..amendments import Amendment, AmendmentKind, apply_amendment
from .types import DisruptionCase
from .validation import targets


def _revise_schedule(case, version, dates, **regeneration):
    amendment = Amendment(
        amendment_id=case.facts.event_id, kind=AmendmentKind.DISRUPTION,
        event_ids=case.affected_event_ids, new_dates=dates,
        reason=case.facts.reason, effective_at=case.facts.occurred_on,
        changes={"disruption_evidence": case.audit_payload()},
    )
    return apply_amendment(version, amendment, **regeneration)


def postpone_events(case: DisruptionCase, version, **regeneration):
    if case.permanent or case.outcome.action_applied != Action.DEFER:
        raise ValueError("Temporary deferral is not authorised")
    for event in targets(case, version, case.facts.disruption):
        if case.facts.disruption == Kind.EXCHANGE_CLOSURE:
            calendar_id = case.policy.rule_for(Kind.EXCHANGE_CLOSURE).calendar_id
            if event.scheduled_at != case.facts.occurred_on or (
                calendar_id and calendar_id != event.calendar_id
            ):
                raise ValueError("Event does not match the closure")
        if case.benchmark_id and event.payload.get("benchmark_id") != case.benchmark_id:
            raise ValueError("Benchmark does not match")
    return _revise_schedule(case, version, {}, **regeneration)
