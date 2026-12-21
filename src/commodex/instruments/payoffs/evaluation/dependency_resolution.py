"""Dependency resolution linking payoffs, registered definitions, and external references (Section 34.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from collections.abc import Mapping

from ..dependencies import get_direct_dependencies, iter_referenced_payoffs
from ..types import PayoffDependency

__all__ = (
    "ResolvedDependencies",
    "resolve_evaluation_dependencies",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedDependencies:
    """Summary of declared payoff dependencies resolved prior to evaluation."""

    payoff_id: str
    dependencies: tuple[PayoffDependency, ...]
    missing_references: tuple[str, ...] = ()

    @property
    def all_resolved(self) -> bool:
        return len(self.missing_references) == 0


def resolve_evaluation_dependencies(
    payoff: Any,
    context: Any = None,
    *,
    registry: Any = None,
) -> ResolvedDependencies:
    """Inspect declared :class:`PayoffDependency` entries and check optional registry references."""
    pid = str(getattr(payoff, "payoff_id", type(payoff).__name__))
    if isinstance(registry, Mapping):
        deps = tuple(dict.fromkeys(edge for item in iter_referenced_payoffs(payoff, registry)
                                   for edge in get_direct_dependencies(item)))
    else:
        deps = get_direct_dependencies(payoff)
    missing = []
    if registry is not None and hasattr(registry, "get"):
        for edge in deps:
            if edge.required and edge.dependency_kind in ("payoff", "reference", "expression", "payoff_reference"):
                try:
                    target = registry.get(edge.target_reference)
                except KeyError:
                    target = None
                if target is None:
                    missing.append(edge.target_reference)
    return ResolvedDependencies(payoff_id=pid, dependencies=deps,
                                missing_references=tuple(dict.fromkeys(missing)))
