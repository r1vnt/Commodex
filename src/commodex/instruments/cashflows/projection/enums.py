"""Enumerations for future cashflow projection methodologies and missing-data handling."""

from __future__ import annotations

from enum import StrEnum

__all__ = (
    "ProjectionMethod",
    "ProjectionMissingDataPolicy",
)


class ProjectionMethod(StrEnum):
    """Supported non-stochastic cashflow projection methodologies."""

    DETERMINISTIC = "deterministic"
    INPUT_BASED = "input_based"
    CONDITIONAL = "conditional"
    PARTIAL = "partial"
    SCENARIO_BASED = "scenario_based"
    SYMBOLIC = "symbolic"


class ProjectionMissingDataPolicy(StrEnum):
    """Behaviour when a required future price, rate, quantity, FX, or event assumption is absent."""

    MARK_UNRESOLVED = "mark_unresolved"
    EMIT_SYMBOLIC = "emit_symbolic"
    ERROR = "error"
    SKIP = "skip"
