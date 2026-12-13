"""Check evidence and applicability before dispatch to lifecycle handlers."""

from ....core.conventions.settlement.exceptions_policy import (
    DisruptionEvent, SettlementDisruptionType as Kind,
)
from ...specifications.identifiers import _text
from ..amendments.types import as_version
from .types import DisruptionCase


def validate_disruption(case: DisruptionCase) -> None:
    if not isinstance(case.facts, DisruptionEvent):
        raise TypeError("Expected Core DisruptionEvent")
    facts = case.facts
    _text(facts.reason, "reason")
    if type(case.permanent) is not bool:
        raise TypeError("permanent must be a boolean")
    for ids in (case.affected_event_ids, facts.affected_obligation_ids):
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate disruption target")
    if facts.disruption in (Kind.MISSING_BENCHMARK, Kind.BENCHMARK_DISCONTINUED):
        _text(case.benchmark_id, "benchmark_id")
    if facts.disruption == Kind.FORCE_MAJEURE:
        _text(case.contractual_status, "contractual_status")
    if facts.disruption in (Kind.FAILED_DELIVERY, Kind.FAILED_PAYMENT, Kind.DELIVERY_SHORTFALL,
                            Kind.DELIVERY_EXCESS) and not facts.affected_obligation_ids:
        raise ValueError("An affected obligation is required")


def require_scope(case, instrument_id, *kinds):
    if case.instrument_id != instrument_id or case.facts.disruption not in kinds:
        raise ValueError("Disruption does not apply to this instrument or operation")


def targets(case, version, kind):
    schedule = as_version(version).schedule
    require_scope(case, schedule.instrument_id, kind)
    if not case.affected_event_ids:
        raise ValueError("Supply explicit affected event IDs")
    events = {e.event_id: e for e in schedule.events}
    for key in case.affected_event_ids:
        event = events[key]
        if event.payload.get("contract_id", case.facts.contract_id) != case.facts.contract_id:
            raise ValueError("Event belongs to a different contract")
        yield event
