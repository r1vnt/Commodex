"""Inventory financing facility payoff — interest, principal repayment, and custody fee (Section 26.2)."""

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
from .base import BaseFinancingPayoff, resolve_accrual_fraction, resolve_rate_decimal

__all__ = ("InventoryFinancePayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class InventoryFinancePayoff(BaseFinancingPayoff):
    """Inventory-backed financing obligation combining interest accrual, scheduled principal, and custody fee."""

    drawn_principal: Decimal | None = None
    drawn_principal_key: str | None = None
    principal_repayment: Decimal = _ZERO
    interest_rate: Decimal | None = None
    interest_rate_key: str | None = None
    spread: Decimal = _ZERO
    start_date: date | None = None
    end_date: date | None = None
    accrual_fraction: Decimal | None = None
    custody_and_monitoring_fee: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.drawn_principal is not None:
            dp = _exact_decimal(self.drawn_principal, "drawn_principal")
            if dp < _ZERO:
                raise ValueError("drawn_principal must be >= 0")
            object.__setattr__(self, "drawn_principal", dp)
        if self.drawn_principal_key is not None:
            object.__setattr__(self, "drawn_principal_key", _text(self.drawn_principal_key, "drawn_principal_key"))
        if self.drawn_principal is None and self.drawn_principal_key is None:
            raise ValueError("InventoryFinancePayoff requires drawn_principal or drawn_principal_key")
        for attr in ("principal_repayment", "custody_and_monitoring_fee"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < _ZERO:
                raise ValueError(f"{attr} must be >= 0")
            object.__setattr__(self, attr, v)
        if self.interest_rate is not None:
            object.__setattr__(self, "interest_rate", _exact_decimal(self.interest_rate, "interest_rate"))
        if self.interest_rate_key is not None:
            object.__setattr__(self, "interest_rate_key", _text(self.interest_rate_key, "interest_rate_key"))
        if self.interest_rate is None and self.interest_rate_key is None:
            raise ValueError("InventoryFinancePayoff requires interest_rate or interest_rate_key")
        object.__setattr__(self, "spread", _exact_decimal(self.spread, "spread"))
        resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        if self.drawn_principal_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:drawn_principal",
                    dependency_kind="financing_input",
                    target_reference=self.drawn_principal_key,
                )
            )
        if self.interest_rate_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:interest_rate",
                    dependency_kind="rate_observable",
                    target_reference=self.interest_rate_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        p, ok_p = resolve_linear_input(
            context,
            self.drawn_principal_key,
            static_value=None if self.drawn_principal_key is not None else self.drawn_principal,
            is_parameter=True,
        )
        r, ok_r = resolve_rate_decimal(context, self.interest_rate_key, static_value=self.interest_rate)
        missing = [
            *([] if (ok_p and p is not None) else [self.drawn_principal_key or "drawn_principal"]),
            *([] if (ok_r and r is not None) else [self.interest_rate_key or "interest_rate"]),
        ]
        if missing or p is None or r is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        alpha = resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )
        interest = p * (r + self.spread) * alpha
        total = interest + self.principal_repayment + self.custody_and_monitoring_fee
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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
                f"interest={format(interest.normalize(), 'f')}",
                f"principal_repayment={format(self.principal_repayment.normalize(), 'f')}",
                f"custody_fee={format(self.custody_and_monitoring_fee.normalize(), 'f')}",
            ),
        )
