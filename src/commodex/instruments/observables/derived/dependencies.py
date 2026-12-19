"""Dependency graph traversal, topological resolution, and cycle detection for derived observables (Section 33.2 & 33.3)."""

from __future__ import annotations

from collections.abc import Mapping

from .types import DerivedObservableDefinition

__all__ = (
    "get_derived_dependencies",
    "detect_derived_cycles",
    "topological_derivation_order",
)


def get_derived_dependencies(
    derived_id: str,
    definitions: Mapping[str, DerivedObservableDefinition],
    *,
    transitive: bool = True,
) -> tuple[str, ...]:
    """Return direct or transitive dependency IDs required to evaluate ``derived_id``."""
    if derived_id not in definitions:
        raise KeyError(f"Unknown derived observable {derived_id!r}")

    direct = definitions[derived_id].input_dependencies
    if not transitive:
        return direct

    cycles = detect_derived_cycles(definitions)
    if cycles:
        raise ValueError(f"Circular derived observable dependency detected: {cycles[0]}")

    ordered: list[str] = []
    seen: set[str] = set()

    def _visit(node_id: str) -> None:
        if node_id not in definitions:
            return
        for dep in definitions[node_id].input_dependencies:
            if dep not in seen:
                seen.add(dep)
                _visit(dep)
                ordered.append(dep)

    _visit(derived_id)
    return tuple(ordered)


def detect_derived_cycles(
    definitions: Mapping[str, DerivedObservableDefinition],
) -> tuple[tuple[str, ...], ...]:
    """Detect any circular dependencies among registered derived observable definitions."""
    cycles: list[tuple[str, ...]] = []
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    stack: list[str] = []

    def _dfs(node_id: str) -> None:
        state[node_id] = 1
        stack.append(node_id)
        defn = definitions.get(node_id)
        if defn is not None:
            for dep in defn.input_dependencies:
                dep_state = state.get(dep, 0)
                if dep_state == 1:
                    idx = stack.index(dep)
                    cycles.append(tuple(stack[idx:] + [dep]))
                elif dep_state == 0 and dep in definitions:
                    _dfs(dep)
        stack.pop()
        state[node_id] = 2

    for key in sorted(definitions):
        if state.get(key, 0) == 0:
            _dfs(key)

    return tuple(cycles)


def topological_derivation_order(
    target_derived_id: str,
    definitions: Mapping[str, DerivedObservableDefinition],
) -> tuple[str, ...]:
    """Return bottom-up evaluation order of derived observables culminating in ``target_derived_id``."""
    if target_derived_id not in definitions:
        raise KeyError(f"Unknown derived observable {target_derived_id!r}")
    cycles = detect_derived_cycles(definitions)
    if cycles:
        raise ValueError(f"Circular derived observable dependency detected: {cycles[0]}")

    order: list[str] = []
    visited: set[str] = set()

    def _visit(node_id: str) -> None:
        if node_id in visited or node_id not in definitions:
            return
        visited.add(node_id)
        for dep in definitions[node_id].input_dependencies:
            _visit(dep)
        order.append(node_id)

    _visit(target_derived_id)
    return tuple(order)
