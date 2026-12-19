"""Hybrid multi-obligation settlement outcome preserving distinct cash/physical/service elements (Section 32.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .types import BaseSettlementOutcome, SettlementOutcomeKind

__all__ = ("HybridSettlementOutcome",)


@dataclass(frozen=True, kw_only=True)
class HybridSettlementOutcome(BaseSettlementOutcome):
    """Groups multiple simultaneous settlement obligations (e.g. physical delivery + cash invoice) without collapsing them."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.HYBRID
    outcomes: tuple[BaseSettlementOutcome, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.HYBRID)
        outs = tuple(self.outcomes)
        if not outs:
            raise ValueError("HybridSettlementOutcome requires at least one constituent outcome")
        for o in outs:
            if not isinstance(o, BaseSettlementOutcome):
                raise TypeError("All hybrid outcomes must be BaseSettlementOutcome instances")
        object.__setattr__(self, "outcomes", outs)
        super().__post_init__()
