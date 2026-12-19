"""Settlement rounding utilities reusing Core Conventions ``RoundingMode`` (Section 32)."""

from __future__ import annotations

from dataclasses import replace

from ....core.conventions.enums import RoundingMode
from ..primitives.rounding import round_value
from .cash import CashSettlementOutcome
from .hybrid import HybridSettlementOutcome
from .types import BaseSettlementOutcome

__all__ = ("apply_settlement_rounding",)


def apply_settlement_rounding(
    outcome: BaseSettlementOutcome,
    *,
    decimals: int = 2,
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> BaseSettlementOutcome:
    """Apply explicit contractual rounding to monetary settlement outcomes without altering non-cash obligations."""
    if isinstance(outcome, CashSettlementOutcome):
        rounded = round_value(outcome.amount, decimals=decimals, rounding_mode=rounding_mode).value
        return replace(
            outcome,
            amount=rounded,
            diagnostics=outcome.diagnostics + (f"rounded({decimals},{rounding_mode.value})",),
        )
    if isinstance(outcome, HybridSettlementOutcome):
        return replace(
            outcome,
            outcomes=tuple(
                apply_settlement_rounding(o, decimals=decimals, rounding_mode=rounding_mode)
                for o in outcome.outcomes
            ),
        )
    return outcome
