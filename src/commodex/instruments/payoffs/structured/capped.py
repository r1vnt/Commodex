"""Capped structured payoff ``min(underlying_payoff, cap_amount)`` (Section 28.1)."""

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

__all__ = ("CappedStructuredPayoff",)


@dataclass(frozen=True, kw_only=True)
class CappedStructuredPayoff(BaseStructuredPayoff):
    """Limits an underlying payoff at an upper contractual cap ``min(Pi, cap_amount)``."""

    underlying_payoff: PayoffProtocol
    cap_amount: Decimal

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "cap_amount", _exact_decimal(self.cap_amount, "cap_amount"))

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
        capped = min(inner.value, self.cap_amount)
        signed = apply_rounding(
            capped * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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
                f"uncapped={format(inner.value.normalize(), 'f')}",
                f"cap={format(self.cap_amount.normalize(), 'f')}",
            ),
        )
