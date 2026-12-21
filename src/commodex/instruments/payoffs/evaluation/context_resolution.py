"""Context resolution and deterministic SHA-256 context fingerprinting (Section 34.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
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


def compute_context_fingerprint(context: Any) -> str:
    from ..fingerprinting import fingerprint_context
    return fingerprint_context(context)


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
