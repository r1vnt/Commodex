"""Dependency resolution linking payoffs, registered definitions, and external references (Section 34.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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
    deps: tuple[PayoffDependency, ...] = ()
    if hasattr(payoff, "get_dependencies"):
        deps = tuple(payoff.get_dependencies())
    elif hasattr(payoff, "dependencies"):
        deps = tuple(getattr(payoff, "dependencies", ()))

    missing: list[str] = []
    if registry is not None:
        for d in deps:
            if d.dependency_kind == "payoff" and d.required:
                if hasattr(registry, "get"):
                    try:
                        registry.get(d.target_reference)
                    except KeyError:
                        missing.append(d.target_reference)
    return ResolvedDependencies(
        payoff_id=pid,
        dependencies=deps,
        missing_references=tuple(dict.fromkeys(missing)),
    )
