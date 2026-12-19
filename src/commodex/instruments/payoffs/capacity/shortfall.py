"""Capacity shortfall penalty payoff ``max(Q_obligated - Q_available, 0) * R_shortfall`` (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseCapacityPayoff

__all__ = ("CapacityShortfallPayoff",)


@dataclass(frozen=True, kw_only=True)
class CapacityShortfallPayoff(BaseCapacityPayoff):
    """Shortfall penalty payable when available capacity falls below obligated capacity."""

    obligated_capacity: Decimal | None = None
    obligated_capacity_key: str | None = None
    available_capacity_key: str
    shortfall_penalty_rate: Decimal
    penalty_cap: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.obligated_capacity is not None:
            object.__setattr__(self, "obligated_capacity", _exact_decimal(self.obligated_capacity, "obligated_capacity"))
        if self.obligated_capacity_key is not None:
            object.__setattr__(
                self, "obligated_capacity_key", _text(self.obligated_capacity_key, "obligated_capacity_key")
            )
        if self.obligated_capacity is None and self.obligated_capacity_key is None:
            raise ValueError("CapacityShortfallPayoff requires obligated_capacity or obligated_capacity_key")
        object.__setattr__(self, "available_capacity_key", _text(self.available_capacity_key, "available_capacity_key"))
        spr = _exact_decimal(self.shortfall_penalty_rate, "shortfall_penalty_rate")
        if spr < Decimal("0"):
            raise ValueError("shortfall_penalty_rate must be >= 0")
        object.__setattr__(self, "shortfall_penalty_rate", spr)
        if self.penalty_cap is not None:
            pc = _exact_decimal(self.penalty_cap, "penalty_cap")
            if pc < Decimal("0"):
                raise ValueError("penalty_cap must be >= 0")
            object.__setattr__(self, "penalty_cap", pc)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_ob, ok_o = resolve_linear_input(
            context, self.obligated_capacity_key, static_value=self.obligated_capacity, is_parameter=True
        )
        q_av, ok_a = resolve_linear_input(context, self.available_capacity_key)
        if not ok_o or q_ob is None or not ok_a or q_av is None:
            miss = [*([] if (ok_o and q_ob is not None) else [self.obligated_capacity_key or "obligated_capacity"]), *([] if (ok_a and q_av is not None) else [self.available_capacity_key])]
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(miss),
            )
        shortfall = max(q_ob - q_av, Decimal("0"))
        pen = shortfall * self.shortfall_penalty_rate
        if self.penalty_cap is not None and pen > self.penalty_cap:
            pen = self.penalty_cap
        # Default HOLDER (capacity provider) pays shortfall penalty (-pen)
        signed = apply_rounding(
            -pen * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=shortfall * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"shortfall_capacity={format(shortfall.normalize(), 'f')}",),
        )
