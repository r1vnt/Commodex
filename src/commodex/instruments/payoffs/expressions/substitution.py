"""Deterministic immutable substitution utilities for parameters, observations, state, variables, and refs (Section 6.5)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..primitives.dimensional import convert_dimensional_value
from ..primitives.types import BooleanValue, DimensionalValue
from .base import ExpressionCycleError, ExpressionNode, coerce_expression
from .constants import Constant
from .references import ExpressionReference
from .state import StateVariable
from .temporal import TerminalObservation
from .variables import ContractParameter, ObservableValue, Variable
from .walking import transform_expression

__all__ = (
    "substitute_variables",
    "substitute_parameters",
    "substitute_observations",
    "substitute_state",
    "inline_references",
)


def _to_replacement_node(raw: Any, expected_unit: str | None) -> ExpressionNode:
    if isinstance(raw, ExpressionNode):
        return raw
    if isinstance(raw, (BooleanValue, bool)):
        return Constant(raw)
    if isinstance(raw, DimensionalValue):
        dv = convert_dimensional_value(raw, expected_unit) if expected_unit and raw.unit != expected_unit else raw
        return Constant(dv)
    return coerce_expression(raw, unit=expected_unit or "1")


def substitute_variables(
    expr: ExpressionNode,
    variables: Mapping[str, Any],
) -> ExpressionNode:
    """Replace matching :class:`Variable` nodes with supplied constants or sub-expressions."""
    if not variables:
        return expr

    def _replace(node: ExpressionNode) -> ExpressionNode:
        if isinstance(node, Variable) and node.name in variables and variables[node.name] is not None:
            return _to_replacement_node(variables[node.name], node.expected_unit)
        return node

    return transform_expression(expr, _replace)


def substitute_parameters(
    expr: ExpressionNode,
    parameters: Mapping[str, Any],
) -> ExpressionNode:
    """Replace matching :class:`ContractParameter` nodes with supplied values or sub-expressions (Section 6.5)."""
    if not parameters:
        return expr

    def _replace(node: ExpressionNode) -> ExpressionNode:
        if isinstance(node, ContractParameter) and node.name in parameters and parameters[node.name] is not None:
            return _to_replacement_node(parameters[node.name], node.expected_unit)
        return node

    return transform_expression(expr, _replace)


def substitute_observations(
    expr: ExpressionNode,
    observations: Mapping[str, Any],
) -> ExpressionNode:
    """Replace matching :class:`ObservableValue` and :class:`TerminalObservation` nodes (Section 6.5)."""
    if not observations:
        return expr

    def _replace(node: ExpressionNode) -> ExpressionNode:
        if isinstance(node, (ObservableValue, TerminalObservation)):
            if node.reference in observations and observations[node.reference] is not None:
                return _to_replacement_node(observations[node.reference], node.expected_unit)
        return node

    return transform_expression(expr, _replace)


def substitute_state(
    expr: ExpressionNode,
    state_values: Mapping[str, Any],
) -> ExpressionNode:
    """Replace matching :class:`StateVariable` nodes with supplied values or sub-expressions."""
    if not state_values:
        return expr

    def _replace(node: ExpressionNode) -> ExpressionNode:
        if isinstance(node, StateVariable) and node.name in state_values and state_values[node.name] is not None:
            return _to_replacement_node(state_values[node.name], node.expected_unit)
        return node

    return transform_expression(expr, _replace)


def inline_references(
    expr: ExpressionNode,
    reference_registry: Mapping[str, ExpressionNode],
) -> ExpressionNode:
    """Recursively expand :class:`ExpressionReference` nodes while guarding against cyclic references."""

    def _expand(node: ExpressionNode, active_stack: tuple[str, ...]) -> ExpressionNode:
        if isinstance(node, ExpressionReference):
            ref_id = node.reference_id
            if ref_id in active_stack:
                chain = " -> ".join((*active_stack, ref_id))
                raise ExpressionCycleError(f"Cyclic expression reference during inlining: {chain}")
            if ref_id not in reference_registry:
                return node
            return _expand(reference_registry[ref_id], (*active_stack, ref_id))

        old_children = node.children()
        if not old_children:
            return node
        new_children = tuple(_expand(child, active_stack) for child in old_children)
        if new_children == old_children:
            return node
        from .walking import rebuild_node

        return rebuild_node(node, new_children)

    return _expand(expr, ())
