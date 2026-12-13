"""Record missing observations without creating replacement prices."""

from ....core.conventions.settlement.exceptions_policy import (
    DisruptionResponseAction as Action, SettlementDisruptionType as Kind,
)
from ..fixing.missing_fixing import record_missing_fixing
from ..fixing.types import FixingSlotStatus, FixingState
from .fallback import resolve_fallback
from .types import DisruptionCase
from .validation import require_scope


def apply_missing_benchmark(case: DisruptionCase, state: FixingState, *, fixing_id: str):
    require_scope(case, state.instrument_id, Kind.MISSING_BENCHMARK)
    slot = state.get_slot(fixing_id)
    if (slot is None or slot.benchmark_id != case.benchmark_id
            or slot.status != FixingSlotStatus.SCHEDULED
            or (slot.postponed_to_date or slot.fixing_date) > case.facts.occurred_on):
        raise ValueError("Expected a due scheduled fixing for the affected benchmark")
    action = case.outcome.action_applied
    replacement = None
    if action in (Action.USE_FALLBACK, Action.SUBSTITUTE_BENCHMARK):
        replacement = resolve_fallback(case)
    return record_missing_fixing(
        state, fixing_id=fixing_id, recorded_at=case.facts.occurred_on,
        source_id=case.source_id, evidence_reference=case.evidence_reference,
        reason=case.facts.reason, substitute_benchmark_id=replacement,
    )
