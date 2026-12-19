"""Conditional settlement outcome preserving unresolved alternative outcomes (Section 32.1)."""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from .types import BaseSettlementOutcome, SettlementOutcomeKind

__all__ = ("ConditionalSettlementOutcome",)


@dataclass(frozen=True, kw_only=True)
class ConditionalSettlementOutcome(BaseSettlementOutcome):
    """Represents a settlement outcome whose realisation depends on an unresolved condition or election."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.CONDITIONAL
    condition_reference: str
    possible_outcomes: tuple[BaseSettlementOutcome, ...]
    selected_outcome: BaseSettlementOutcome | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.CONDITIONAL)
        object.__setattr__(self, "condition_reference", _text(self.condition_reference, "condition_reference"))
        poss = tuple(self.possible_outcomes)
        if not poss:
            raise ValueError("ConditionalSettlementOutcome requires at least one possible outcome")
        for o in poss:
            if not isinstance(o, BaseSettlementOutcome):
                raise TypeError("possible_outcomes must contain BaseSettlementOutcome instances")
        if self.selected_outcome is not None and not isinstance(self.selected_outcome, BaseSettlementOutcome):
            raise TypeError("selected_outcome must be a BaseSettlementOutcome or None")
        object.__setattr__(self, "possible_outcomes", poss)
        super().__post_init__()

    @property
    def is_resolved(self) -> bool:
        return self.selected_outcome is not None
