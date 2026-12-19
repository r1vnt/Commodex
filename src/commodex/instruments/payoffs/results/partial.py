"""Partial payoff result combining known realised components with outstanding requirements (Section 33.3)."""

from __future__ import annotations

from collections.abc import Sequence

from ...observables.types import ObservationReference
from ..enums import EvaluationMode, EvaluationStatus
from ..types import PayoffReference, PayoffRequirement, PayoffState
from .base import PayoffResult
from .diagnostics import PayoffDiagnostic
from .types import ConsumedObservationRecord, PayoffComponentResult

__all__ = ("build_partial_result",)


def build_partial_result(
    *,
    payoff_reference: PayoffReference,
    known_components: Sequence[PayoffComponentResult],
    outstanding_requirements: Sequence[PayoffRequirement],
    evaluation_mode: EvaluationMode = EvaluationMode.PARTIAL,
    consumed_observations: Sequence[ObservationReference | ConsumedObservationRecord] = (),
    state_before: PayoffState | None = None,
    state_after: PayoffState | None = None,
    diagnostics: Sequence[PayoffDiagnostic] = (),
    context_fingerprint: str | None = None,
) -> PayoffResult:
    """Build an explicit ``PARTIAL`` :class:`PayoffResult` preserving known components + unresolved requirements."""
    reqs = tuple(outstanding_requirements)
    if not reqs:
        raise ValueError("build_partial_result requires at least one outstanding PayoffRequirement")
    return PayoffResult(
        payoff_reference=payoff_reference,
        evaluation_status=EvaluationStatus.PARTIAL,
        evaluation_mode=evaluation_mode,
        components=tuple(known_components),
        consumed_observations=tuple(consumed_observations),
        outstanding_requirements=reqs,
        state_before=state_before,
        state_after=state_after,
        diagnostics=tuple(diagnostics),
        context_fingerprint=context_fingerprint,
    )
