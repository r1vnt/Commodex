"""Requirement inspection and missing-input detection (Section 34.2 & 34.3)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..conditional.base import resolve_condition_value
from ..expressions.base import ExpressionNode
from ..expressions.dependency_graph import get_expression_dependencies
from ..types import PayoffDefinition
from .types import InputRequirementSummary

__all__ = (
    "get_required_inputs",
    "get_missing_inputs",
    "resolve_input_requirements",
)


def _extract_target_id(payoff: Any) -> str:
    if isinstance(payoff, ExpressionNode):
        return type(payoff).__name__
    if isinstance(payoff, PayoffDefinition):
        return str(payoff.payoff_id)
    return str(getattr(payoff, "payoff_id", type(payoff).__name__))


def get_required_inputs(payoff: Any) -> tuple[str, ...]:
    """Return canonical ordered tuple of all required observation/parameter/state input keys (Section 34.3)."""
    keys: list[str] = []

    if isinstance(payoff, ExpressionNode):
        for dep in get_expression_dependencies(payoff):
            keys.append(dep.name)
        return tuple(dict.fromkeys(keys))

    if isinstance(payoff, PayoffDefinition):
        for r in payoff.requirements:
            keys.append(r.input_name)
        for d in payoff.dependencies:
            keys.append(d.target_reference)
        if payoff.expression is not None and isinstance(payoff.expression.root, ExpressionNode):
            for dep in get_expression_dependencies(payoff.expression.root):
                keys.append(dep.name)
        return tuple(dict.fromkeys(keys))

    if hasattr(payoff, "get_underlying_references"):
        try:
            keys.extend(str(k) for k in payoff.get_underlying_references())
        except Exception:
            pass
    if hasattr(payoff, "get_dependencies"):
        try:
            for d in payoff.get_dependencies():
                if getattr(d, "required", True):
                    keys.append(str(d.target_reference))
        except Exception:
            pass
    if hasattr(payoff, "get_requirements"):
        try:
            for req in payoff.get_requirements():
                if hasattr(req, "observable_reference"):
                    keys.append(str(req.observable_reference))
                elif hasattr(req, "input_name"):
                    keys.append(str(req.input_name))
        except Exception:
            pass

    return tuple(dict.fromkeys(k for k in keys if k))


def _input_available(context: Any, key: str) -> bool:
    if context is None:
        return False
    _, found = resolve_condition_value(context, key)
    if found:
        return True
    if not isinstance(context, Mapping):
        snap = getattr(context, "observation_snapshot", None)
        if snap is not None and hasattr(snap, "get_series"):
            if snap.get_series(key) is not None:
                return True
        hyp = getattr(context, "hypothetical_observations", None)
        if isinstance(hyp, Mapping) and key in hyp and hyp[key] is not None:
            return True
    return False


def resolve_input_requirements(payoff: Any, context: Any) -> InputRequirementSummary:
    """Partition required inputs into ``resolved_inputs`` and ``missing_inputs`` under ``context``."""
    req = get_required_inputs(payoff)
    resolved: list[str] = []
    missing: list[str] = []
    for k in req:
        if _input_available(context, k):
            resolved.append(k)
        else:
            missing.append(k)
    return InputRequirementSummary(
        payoff_id=_extract_target_id(payoff),
        required_inputs=req,
        resolved_inputs=tuple(resolved),
        missing_inputs=tuple(missing),
    )


def get_missing_inputs(payoff: Any, context: Any) -> tuple[str, ...]:
    """Return the exact tuple of required inputs unavailable in ``context`` (Section 34.3)."""
    return resolve_input_requirements(payoff, context).missing_inputs
