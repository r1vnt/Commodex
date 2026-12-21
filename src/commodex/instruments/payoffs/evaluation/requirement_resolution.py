"""Requirement inspection and missing-input detection (Section 34.2 & 34.3)."""

from __future__ import annotations

from typing import Any

from ..requirements import get_requirements, resolve_requirements
from .types import InputRequirementSummary

__all__ = (
    "get_required_inputs",
    "get_missing_inputs",
    "resolve_input_requirements",
)


def get_required_inputs(payoff: Any) -> tuple[str, ...]:
    """Legacy name-only projection of the typed declarations."""
    return tuple(dict.fromkeys(req.input_name for req in get_requirements(payoff) if req.required))


def resolve_input_requirements(payoff: Any, context: Any, *, registry=None, functions=None) -> InputRequirementSummary:
    options = {"functions": functions} if functions is not None else {}
    result = resolve_requirements(payoff, context, registry=registry,
                                  bindings=getattr(payoff, "parameters", None), **options)
    names = tuple(dict.fromkeys(r.input_name for r in result.requirements if r.required))
    missing = {r.input_name for r in result.unresolved}
    return InputRequirementSummary(
        payoff_id=str(getattr(payoff, "payoff_id", type(payoff).__name__)),
        required_inputs=names,
        resolved_inputs=tuple(name for name in names if name not in missing),
        missing_inputs=tuple(name for name in names if name in missing),
    )


def get_missing_inputs(payoff: Any, context: Any) -> tuple[str, ...]:
    return resolve_input_requirements(payoff, context).missing_inputs
