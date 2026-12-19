"""Fixed simple interest accrual ``I = P * r * alpha`` using Core day-count conventions (Section 26.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff, resolve_accrual_fraction

__all__ = (
    "compute_simple_interest",
    "FixedInterestPayoff",
)

_ZERO = Decimal("0")


def compute_simple_interest(
    principal: Decimal,
    annual_rate: Decimal,
    accrual_fraction: Decimal,
) -> Decimal:
    """Compute exact simple interest ``I = P * r * alpha``."""
    p = _exact_decimal(principal, "principal")
    r = _exact_decimal(annual_rate, "annual_rate")
    a = _exact_decimal(accrual_fraction, "accrual_fraction")
    if p < _ZERO or a < _ZERO:
        raise ValueError("principal and accrual_fraction must be >= 0")
    return p * r * a


@dataclass(frozen=True, kw_only=True)
class FixedInterestPayoff(BaseFinancingPayoff):
    """Fixed-rate interest accrual ``I = P * r * alpha`` delegating ``alpha`` to Core day-count."""

    fixed_rate: Decimal  # Annualised decimal rate (e.g. 0.06 = 6%)
    principal: Decimal | None = None
    principal_key: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    accrual_fraction: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "fixed_rate", _exact_decimal(self.fixed_rate, "fixed_rate"))
        if self.principal is not None:
            p = _exact_decimal(self.principal, "principal")
            if p < _ZERO:
                raise ValueError("principal must be >= 0")
            object.__setattr__(self, "principal", p)
        if self.principal_key is not None:
            object.__setattr__(self, "principal_key", _text(self.principal_key, "principal_key"))
        if self.principal is None and self.principal_key is None:
            raise ValueError("FixedInterestPayoff requires principal or principal_key")
        # Validate day-count / accrual fraction eagerly
        resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        if self.principal_key is None:
            return ()
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:principal",
                dependency_kind="financing_input",
                target_reference=self.principal_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        p, ok_p = resolve_linear_input(
            context,
            self.principal_key,
            static_value=None if self.principal_key is not None else self.principal,
            is_parameter=True,
        )
        if not ok_p or p is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.principal_key or "principal",),
            )
        alpha = resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )
        interest = compute_simple_interest(p, self.fixed_rate, alpha)
        signed = apply_rounding(
            interest * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=p * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"day_count={self.day_count_convention}",
                f"accrual_fraction={format(alpha.normalize(), 'f')}",
                f"fixed_rate={format(self.fixed_rate.normalize(), 'f')}",
            ),
        )
