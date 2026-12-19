"""Composite multi-component payoff result preserving heterogeneous monetary & physical legs (Section 33.4).

Example (Section 33.4): USD 100,000 + EUR 50,000 + delivery of 10,000 MWh MUST remain three
separate components until an explicitly authorised conversion or aggregation is requested.
"""

from __future__ import annotations

from collections.abc import Sequence

from ...observables.types import ObservationReference
from ..enums import EvaluationMode, EvaluationStatus
from ..types import PayoffReference, PayoffRequirement, PayoffState
from .base import PayoffResult
from .diagnostics import PayoffDiagnostic
from .types import ConsumedObservationRecord, PayoffComponentResult

__all__ = ("build_composite_result",)


def build_composite_result(
    *,
    payoff_reference: PayoffReference,
    components: Sequence[PayoffComponentResult],
    evaluation_mode: EvaluationMode = EvaluationMode.REALISED,
    evaluation_status: EvaluationStatus = EvaluationStatus.COMPLETE,
    consumed_observations: Sequence[ObservationReference | ConsumedObservationRecord] = (),
    outstanding_requirements: Sequence[PayoffRequirement] = (),
    state_before: PayoffState | None = None,
    state_after: PayoffState | None = None,
    diagnostics: Sequence[PayoffDiagnostic] = (),
    context_fingerprint: str | None = None,
) -> PayoffResult:
    """Assemble heterogeneous components into a :class:`PayoffResult` without collapsing currencies or units."""
    comps = tuple(components)
    if not comps:
        raise ValueError("build_composite_result requires at least one PayoffComponentResult")
    return PayoffResult(
        payoff_reference=payoff_reference,
        evaluation_status=evaluation_status,
        evaluation_mode=evaluation_mode,
        components=comps,
        consumed_observations=tuple(consumed_observations),
        outstanding_requirements=tuple(outstanding_requirements),
        state_before=state_before,
        state_after=state_after,
        diagnostics=tuple(diagnostics),
        context_fingerprint=context_fingerprint,
    )
