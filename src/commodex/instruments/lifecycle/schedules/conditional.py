"""Specification-driven conditional schedule branches (e.g., physical vs. cash, optional exercise)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ...specifications.identifiers import _text
from .anchors import EventAnchorRule

__all__ = (
    "ConditionalBranch",
    "evaluate_conditional_branches",
)


@dataclass(frozen=True, slots=True)
class ConditionalBranch:
    """Conditional set of schedule rules activated only when ``condition_key == expected_value``."""

    branch_id: str
    condition_key: str
    rules: tuple[EventAnchorRule, ...]
    expected_value: object = True
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "branch_id", _text(self.branch_id, "branch_id"))
        object.__setattr__(self, "condition_key", _text(self.condition_key, "condition_key"))
        rules_tuple = tuple(self.rules)
        if any(not isinstance(r, EventAnchorRule) for r in rules_tuple):
            raise TypeError("rules must contain EventAnchorRule instances")
        object.__setattr__(self, "rules", rules_tuple)


def evaluate_conditional_branches(
    branches: Iterable[ConditionalBranch],
    flags: Mapping[str, object] | None = None,
) -> tuple[EventAnchorRule, ...]:
    """Return rules from all conditional branches matching ``flags`` in deterministic order."""
    flag_map = flags or {}
    active: list[EventAnchorRule] = []
    for branch in branches:
        if branch.condition_key in flag_map and flag_map[branch.condition_key] == branch.expected_value:
            active.extend(branch.rules)
    return tuple(active)
