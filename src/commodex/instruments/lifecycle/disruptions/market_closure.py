"""Use only dates provided by the applicable calendar decision."""

from ....core.conventions.settlement.exceptions_policy import (
    DisruptionResponseAction as Action, SettlementDisruptionType as Kind,
)
from .postponement import _revise_schedule, postpone_events
from .types import DisruptionCase
from .validation import targets


def apply_market_closure(case: DisruptionCase, version, **regeneration):
    if case.facts.disruption != Kind.EXCHANGE_CLOSURE:
        raise ValueError("Expected an exchange closure")
    if case.outcome.action_applied == Action.DEFER:
        return postpone_events(case, version, **regeneration)
    if case.outcome.action_applied != Action.ADJUST_CALENDAR:
        raise ValueError("No calendar adjustment authorised")
    calendar_id = case.policy.rule_for(Kind.EXCHANGE_CLOSURE).calendar_id
    if case.outcome.adjusted_date == case.facts.occurred_on:
        raise ValueError("Replacement date falls on the reported closure")
    dates = {}
    for event in targets(case, version, Kind.EXCHANGE_CLOSURE):
        if event.calendar_id != calendar_id or event.scheduled_at != case.facts.occurred_on:
            raise ValueError("Event does not match the closed calendar and date")
        dates[event.event_id] = case.outcome.adjusted_date
    return _revise_schedule(case, version, dates, **regeneration)
