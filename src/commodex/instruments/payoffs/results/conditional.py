"""Conditional result component preserving alternative contractual outcomes (Section 33.3)."""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from .types import PayoffComponentResult, ResultCategory

__all__ = ("ConditionalResultComponent",)


@dataclass(frozen=True, kw_only=True)
class ConditionalResultComponent(PayoffComponentResult):
    """Represents several possible contractual outcomes pending resolution of ``condition_reference``."""

    category: ResultCategory = ResultCategory.CONDITIONAL
    condition_reference: str
    possible_components: tuple[PayoffComponentResult, ...]
    selected_component: PayoffComponentResult | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", ResultCategory.CONDITIONAL)
        object.__setattr__(self, "condition_reference", _text(self.condition_reference, "condition_reference"))
        poss = tuple(self.possible_components)
        if not poss:
            raise ValueError("ConditionalResultComponent requires at least one possible component")
        for p in poss:
            if not isinstance(p, PayoffComponentResult):
                raise TypeError("possible_components must contain PayoffComponentResult instances")
        if self.selected_component is not None and not isinstance(self.selected_component, PayoffComponentResult):
            raise TypeError("selected_component must be a PayoffComponentResult or None")
        object.__setattr__(self, "possible_components", poss)
        super().__post_init__()

    @property
    def is_resolved(self) -> bool:
        return self.selected_component is not None
