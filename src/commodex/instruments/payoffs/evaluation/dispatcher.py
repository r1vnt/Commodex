"""Deterministic backend dispatcher mapping payoffs and modes to evaluation backends (Section 34.2)."""

from __future__ import annotations

from typing import Any

from ..base import PayoffCapability
from ..enums import EvaluationMode
from ..expressions.base import ExpressionNode
from ..types import PayoffDefinition
from .types import EvaluationBackendKind, EvaluationOptions

__all__ = ("select_evaluation_backend",)


def select_evaluation_backend(
    payoff: Any,
    *,
    evaluation_mode: EvaluationMode = EvaluationMode.REALISED,
    options: EvaluationOptions | None = None,
) -> EvaluationBackendKind:
    """Select the canonical evaluation backend for ``payoff`` under ``evaluation_mode``."""
    if options is not None and options.backend_override is not None:
        return options.backend_override
    if evaluation_mode is EvaluationMode.SYMBOLIC:
        return EvaluationBackendKind.SYMBOLIC
    if evaluation_mode is EvaluationMode.PARTIAL:
        return EvaluationBackendKind.PARTIAL
    if isinstance(payoff, ExpressionNode):
        return EvaluationBackendKind.EXPRESSION
    if isinstance(payoff, PayoffDefinition):
        if payoff.expression is not None:
            return EvaluationBackendKind.EXPRESSION
        return EvaluationBackendKind.SCALAR

    caps: frozenset[PayoffCapability] = frozenset(getattr(payoff, "CAPABILITIES", ()))
    if PayoffCapability.STATE_DEPENDENT in caps:
        return EvaluationBackendKind.STATEFUL
    if PayoffCapability.PATH_DEPENDENT in caps:
        return EvaluationBackendKind.PATH
    if PayoffCapability.CONDITIONAL in caps:
        return EvaluationBackendKind.CONDITIONAL
    if PayoffCapability.COMPOSITE in caps:
        return EvaluationBackendKind.COMPOSITE
    if PayoffCapability.PERIODIC in caps:
        return EvaluationBackendKind.PERIODIC
    if PayoffCapability.TERMINAL in caps:
        return EvaluationBackendKind.TERMINAL
    return EvaluationBackendKind.SCALAR
