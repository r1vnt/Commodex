"""Dependency extraction, dependency graph construction, and cyclic reference detection (Section 6.5 & 6.6)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .base import ExpressionCycleError, ExpressionNode
from .currency import CurrencyConversion
from .functions import RegisteredFunction
from .path import ObservationCount, PathMaximum, PathMinimum
from .references import ExpressionReference
from .state import StateVariable
from .temporal import HistoricalObservation, TerminalObservation
from .types import ExpressionDependency, ExpressionDependencyKind
from .variables import ContractParameter, ObservableValue, Variable
from .walking import walk_expression

__all__ = (
    "ExpressionDependencyGraph",
    "get_expression_dependencies",
    "build_expression_dependency_graph",
    "detect_expression_cycles",
)


@dataclass(frozen=True, slots=True)
class ExpressionDependencyGraph:
    """Immutable dependency graph for a declarative payoff expression and its referenced sub-expressions."""

    root_id: str
    dependencies: tuple[ExpressionDependency, ...]
    edges: tuple[tuple[str, str], ...]
    expression_references: tuple[str, ...]
    cycles: tuple[tuple[str, ...], ...] = ()

    @property
    def has_cycles(self) -> bool:
        return bool(self.cycles)


def _direct_dependencies(expr: ExpressionNode) -> tuple[ExpressionDependency, ...]:
    seen: dict[tuple[ExpressionDependencyKind, str, str | None], ExpressionDependency] = {}
    for node in walk_expression(expr, order="preorder"):
        dep: ExpressionDependency | None = None
        if isinstance(node, ObservableValue):
            dep = ExpressionDependency(ExpressionDependencyKind.OBSERVABLE, node.reference, node.expected_unit)
        elif isinstance(node, TerminalObservation):
            detail = node.observation_date.isoformat() if node.observation_date else "terminal"
            dep = ExpressionDependency(ExpressionDependencyKind.OBSERVABLE, node.reference, node.expected_unit, detail)
        elif isinstance(node, HistoricalObservation):
            detail = node.observation_date.isoformat() if node.observation_date else f"offset:{node.offset}"
            dep = ExpressionDependency(ExpressionDependencyKind.OBSERVABLE, node.reference, node.expected_unit, detail)
        elif isinstance(node, (PathMaximum, PathMinimum)):
            dep = ExpressionDependency(
                ExpressionDependencyKind.OBSERVABLE, node.reference, node.expected_unit, node.node_type
            )
        elif isinstance(node, ObservationCount):
            dep = ExpressionDependency(ExpressionDependencyKind.OBSERVABLE, node.reference, "1", "observation_count")
        elif isinstance(node, ContractParameter):
            dep = ExpressionDependency(ExpressionDependencyKind.PARAMETER, node.name, node.expected_unit)
        elif isinstance(node, StateVariable):
            dep = ExpressionDependency(ExpressionDependencyKind.STATE, node.name, node.expected_unit)
        elif isinstance(node, Variable):
            dep = ExpressionDependency(ExpressionDependencyKind.VARIABLE, node.name, node.expected_unit)
        elif isinstance(node, ExpressionReference):
            dep = ExpressionDependency(ExpressionDependencyKind.REFERENCE, node.reference_id)
        elif isinstance(node, CurrencyConversion) and node.fx_reference is not None:
            dep = ExpressionDependency(ExpressionDependencyKind.FX, node.fx_reference, detail=node.target_currency)
        elif isinstance(node, RegisteredFunction):
            dep = ExpressionDependency(ExpressionDependencyKind.FUNCTION, node.name)
        if dep is not None:
            key = (dep.kind, dep.name, dep.expected_unit)
            if key not in seen:
                seen[key] = dep
    return tuple(sorted(seen.values(), key=lambda d: (d.kind.value, d.name, d.expected_unit or "")))


def detect_expression_cycles(
    expr: ExpressionNode,
    reference_registry: Mapping[str, ExpressionNode] | None = None,
    *,
    root_id: str = "<root>",
) -> tuple[tuple[str, ...], ...]:
    """Detect any cyclic :class:`ExpressionReference` chains reachable from ``expr``."""
    registry = reference_registry or {}
    cycles: list[tuple[str, ...]] = []

    def _dfs(current_id: str, node: ExpressionNode, stack: list[str], visited_done: set[str]) -> None:
        for child in walk_expression(node, order="preorder"):
            if isinstance(child, ExpressionReference):
                ref_id = child.reference_id
                if ref_id in stack:
                    idx = stack.index(ref_id)
                    cycles.append(tuple(stack[idx:] + [ref_id]))
                    continue
                if ref_id in registry and ref_id not in visited_done:
                    stack.append(ref_id)
                    _dfs(ref_id, registry[ref_id], stack, visited_done)
                    stack.pop()
                    visited_done.add(ref_id)

    _dfs(root_id, expr, [root_id], set())
    # Deduplicate preserving order
    unique: list[tuple[str, ...]] = []
    for c in cycles:
        if c not in unique:
            unique.append(c)
    return tuple(unique)


def get_expression_dependencies(
    expr: ExpressionNode,
    *,
    reference_registry: Mapping[str, ExpressionNode] | None = None,
) -> tuple[ExpressionDependency, ...]:
    """Extract all direct and transitive dependencies from ``expr``, raising on cyclic references."""
    if not isinstance(expr, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(expr).__name__})")
    cycles = detect_expression_cycles(expr, reference_registry)
    if cycles:
        chain = " -> ".join(cycles[0])
        raise ExpressionCycleError(f"Cyclic expression reference detected: {chain}")

    registry = reference_registry or {}
    collected: dict[tuple[ExpressionDependencyKind, str, str | None], ExpressionDependency] = {}
    visited_refs: set[str] = set()

    def _collect(node: ExpressionNode) -> None:
        for dep in _direct_dependencies(node):
            key = (dep.kind, dep.name, dep.expected_unit)
            if key not in collected:
                collected[key] = dep
            if dep.kind is ExpressionDependencyKind.REFERENCE and dep.name in registry and dep.name not in visited_refs:
                visited_refs.add(dep.name)
                _collect(registry[dep.name])

    _collect(expr)
    return tuple(sorted(collected.values(), key=lambda d: (d.kind.value, d.name, d.expected_unit or "")))


def build_expression_dependency_graph(
    expr: ExpressionNode,
    *,
    reference_registry: Mapping[str, ExpressionNode] | None = None,
    root_id: str = "<root>",
) -> ExpressionDependencyGraph:
    """Build a complete :class:`ExpressionDependencyGraph` including edges and any detected cycles."""
    registry = reference_registry or {}
    cycles = detect_expression_cycles(expr, registry, root_id=root_id)

    edges: list[tuple[str, str]] = []
    refs_seen: list[str] = []
    deps_map: dict[tuple[ExpressionDependencyKind, str, str | None], ExpressionDependency] = {}
    visited: set[str] = set()

    def _walk_graph(src_id: str, node: ExpressionNode) -> None:
        if src_id in visited:
            return
        visited.add(src_id)
        for dep in _direct_dependencies(node):
            key = (dep.kind, dep.name, dep.expected_unit)
            if key not in deps_map:
                deps_map[key] = dep
            edges.append((src_id, f"{dep.kind.value}:{dep.name}"))
            if dep.kind is ExpressionDependencyKind.REFERENCE:
                if dep.name not in refs_seen:
                    refs_seen.append(dep.name)
                if dep.name in registry:
                    _walk_graph(dep.name, registry[dep.name])

    _walk_graph(root_id, expr)
    return ExpressionDependencyGraph(
        root_id=root_id,
        dependencies=tuple(sorted(deps_map.values(), key=lambda d: (d.kind.value, d.name, d.expected_unit or ""))),
        edges=tuple(edges),
        expression_references=tuple(refs_seen),
        cycles=cycles,
    )
