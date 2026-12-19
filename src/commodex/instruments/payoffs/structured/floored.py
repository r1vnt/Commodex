"""Floored structured payoff ``max(underlying_payoff, floor_amount)`` (Section 28.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..base import PayoffProtocol
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff

__all__ = ("FlooredStructuredPayoff",)


@dataclass(frozen=True, kw_only=True)
class FlooredStructuredPayoff(BaseStructuredPayoff):
    """Establishes a contractual minimum payoff ``max(Pi, floor_amount)``."""

    underlying_payoff: PayoffProtocol
    floor_amount: Decimal

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "floor_amount", _exact_decimal(self.floor_amount, "floor_amount"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self.underlying_payoff.get_dependencies()

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        inner = self.underlying_payoff.evaluate(context)
        if inner.status is not EvaluationStatus.COMPLETE or inner.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=inner.status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=inner.unresolved_requirements,
                component_results=(inner,),
            )
        floored = max(inner.value, self.floor_amount)
        signed = apply_rounding(
            floored * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            component_results=(inner,),
            diagnostics=(
                f"unfloored={format(inner.value.normalize(), 'f')}",
                f"floor={format(self.floor_amount.normalize(), 'f')}",
            ),
        )
