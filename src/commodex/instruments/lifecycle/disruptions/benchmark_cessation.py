"""Version the affected reference chain following benchmark cessation."""

from dataclasses import replace

from ....core.conventions.settlement.exceptions_policy import SettlementDisruptionType as Kind
from ..amendments import apply_amendment, benchmark_amendment
from .fallback import resolve_fallback
from .types import DisruptionCase
from .validation import targets


def apply_benchmark_cessation(case: DisruptionCase, version, **regeneration):
    replacement = resolve_fallback(case)
    for event in targets(case, version, Kind.BENCHMARK_DISCONTINUED):
        if event.payload.get("benchmark_id") != case.benchmark_id:
            raise ValueError("Affected event does not reference the discontinued benchmark")
    amendment = benchmark_amendment(
        case.affected_event_ids, replacement, amendment_id=case.facts.event_id,
        reason=case.facts.reason, effective_at=case.facts.occurred_on,
    )
    amendment = replace(amendment, changes={
        **amendment.changes, "previous_benchmark_id": case.benchmark_id,
        "disruption_evidence": case.audit_payload(),
    })
    return apply_amendment(version, amendment, **regeneration)
