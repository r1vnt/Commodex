"""Minimum payment / contractual make-whole floor payoff wrapping a financing payoff (Section 26)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff

__all__ = ("MinimumPaymentPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class MinimumPaymentPayoff(BaseFinancingPayoff):
    """Enforces contractual minimum payment floor ``max(underlying_payment, minimum_payment_amount)``."""

    minimum_payment_amount: Decimal
    underlying_payoff: BaseFinancingPayoff | None = None
    payment_amount_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        mp = _exact_decimal(self.minimum_payment_amount, "minimum_payment_amount")
        if mp < _ZERO:
            raise ValueError("minimum_payment_amount must be >= 0")
        object.__setattr__(self, "minimum_payment_amount", mp)
        if self.underlying_payoff is not None:
            if not isinstance(self.underlying_payoff, BaseFinancingPayoff):
                raise TypeError("underlying_payoff must be a BaseFinancingPayoff")
            if self.underlying_payoff.currency != self.currency:
                raise ValueError("MinimumPaymentPayoff currency must match underlying_payoff currency")
        if self.payment_amount_key is not None:
            object.__setattr__(self, "payment_amount_key", _text(self.payment_amount_key, "payment_amount_key"))
        if self.underlying_payoff is None and self.payment_amount_key is None:
            raise ValueError("MinimumPaymentPayoff requires underlying_payoff or payment_amount_key")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        if self.underlying_payoff is not None:
            return self.underlying_payoff.get_dependencies()
        assert self.payment_amount_key is not None
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:payment",
                dependency_kind="financing_input",
                target_reference=self.payment_amount_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp_results: tuple[PayoffResult, ...] = ()
        if self.underlying_payoff is not None:
            inner = self.underlying_payoff.evaluate(context)
            comp_results = (inner,)
            if inner.status is not EvaluationStatus.COMPLETE or inner.value is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=inner.status,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=inner.unresolved_requirements,
                    component_results=comp_results,
                )
            base_val = inner.value
        else:
            val, ok = resolve_linear_input(context, self.payment_amount_key)
            if not ok or val is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.payment_amount_key or "payment_amount",),
                )
            base_val = val

        floored = max(base_val, self.minimum_payment_amount)
        top_up = max(self.minimum_payment_amount - base_val, _ZERO)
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
            component_results=comp_results,
            diagnostics=(
                f"base_payment={format(base_val.normalize(), 'f')}",
                f"minimum_top_up={format(top_up.normalize(), 'f')}",
            ),
        )
