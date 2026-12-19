"""Context resolution and deterministic SHA-256 context fingerprinting (Section 34.2)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from ..context import PayoffContext
from ..enums import EvaluationMode
from ..types import PayoffState

__all__ = (
    "ResolvedEvaluationContext",
    "compute_context_fingerprint",
    "resolve_evaluation_context",
)

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _canonical_json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return f"Decimal({format(obj.normalize(), 'f')})"
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, Mapping):
        return {str(k): _canonical_json_default(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (list, tuple)):
        return [_canonical_json_default(x) for x in obj]
    if hasattr(obj, "value") and not isinstance(obj, (str, bytes)):
        return str(obj.value)
    return str(obj)


def compute_context_fingerprint(context: Any) -> str:
    """Compute a deterministic SHA-256 fingerprint for a :class:`PayoffContext` or mapping."""
    if context is None:
        payload: dict[str, Any] = {"kind": "empty"}
    elif isinstance(context, PayoffContext):
        payload = {
            "kind": "PayoffContext",
            "mode": context.evaluation_mode.value,
            "effective_at": context.effective_at.isoformat(),
            "knowledge_time": context.knowledge_time.isoformat(),
            "obs_snap": getattr(context.observation_snapshot, "snapshot_id", None),
            "hyp_obs": dict(context.hypothetical_observations),
            "params": dict(context.contractual_parameters.values) if context.contractual_parameters else None,
            "state_id": context.contractual_state.state_id if context.contractual_state else None,
            "state_vals": dict(context.contractual_state.values) if context.contractual_state else None,
            "decisions": [
                (d.decision_id, d.exercised, str(d.exercise_quantity))
                for d in context.exercise_decisions
            ],
        }
    elif isinstance(context, Mapping):
        payload = {"kind": "Mapping", "data": dict(context)}
    else:
        payload = {"kind": type(context).__name__, "repr": repr(context)}

    encoded = json.dumps(payload, sort_keys=True, default=_canonical_json_default).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedEvaluationContext:
    """Normalised evaluation context with explicit mode, timestamps, state, and fingerprint."""

    raw_context: Any
    evaluation_mode: EvaluationMode
    effective_at: datetime
    knowledge_time: datetime
    state_before: PayoffState | None
    context_fingerprint: str


def resolve_evaluation_context(
    context: Any,
    *,
    mode_override: EvaluationMode | None = None,
) -> ResolvedEvaluationContext:
    """Normalise ``PayoffContext``, mapping, or ``None`` into a :class:`ResolvedEvaluationContext`."""
    if isinstance(context, PayoffContext):
        mode = mode_override or context.evaluation_mode
        return ResolvedEvaluationContext(
            raw_context=context,
            evaluation_mode=mode,
            effective_at=context.effective_at,
            knowledge_time=context.knowledge_time,
            state_before=context.contractual_state,
            context_fingerprint=compute_context_fingerprint(context),
        )
    mode = mode_override or EvaluationMode.SCENARIO
    state_before = None
    if isinstance(context, Mapping):
        cand = context.get("contractual_state") or context.get("state")
        if isinstance(cand, PayoffState):
            state_before = cand
    return ResolvedEvaluationContext(
        raw_context=context,
        evaluation_mode=mode,
        effective_at=_EPOCH,
        knowledge_time=_EPOCH,
        state_before=state_before,
        context_fingerprint=compute_context_fingerprint(context),
    )
