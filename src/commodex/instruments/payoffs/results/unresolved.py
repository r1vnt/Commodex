"""Unresolved payoff result strictly distinguished from a genuine zero payoff (Section 33.3 & 33.4)."""

from __future__ import annotations

from collections.abc import Sequence

from ..enums import EvaluationMode, EvaluationStatus
from ..types import PayoffReference, PayoffRequirement, PayoffState
from .base import PayoffResult
from .diagnostics import PayoffDiagnostic

__all__ = ("build_unresolved_result",)


def build_unresolved_result(
    *,
    payoff_reference: PayoffReference,
    outstanding_requirements: Sequence[PayoffRequirement],
    evaluation_mode: EvaluationMode = EvaluationMode.REALISED,
    state_before: PayoffState | None = None,
    diagnostics: Sequence[PayoffDiagnostic] = (),
    context_fingerprint: str | None = None,
) -> PayoffResult:
    """Build an ``UNRESOLVED`` :class:`PayoffResult` (guaranteed ``is_zero == False``)."""
    reqs = tuple(outstanding_requirements)
    if not reqs:
        raise ValueError("build_unresolved_result requires at least one outstanding PayoffRequirement")
    return PayoffResult(
        payoff_reference=payoff_reference,
        evaluation_status=EvaluationStatus.UNRESOLVED,
        evaluation_mode=evaluation_mode,
        components=(),
        outstanding_requirements=reqs,
        state_before=state_before,
        state_after=None,
        diagnostics=tuple(diagnostics),
        context_fingerprint=context_fingerprint,
    )
