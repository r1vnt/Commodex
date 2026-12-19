"""Deferred commercial trade-credit payment payoff with credit and overdue interest (Section 26.2)."""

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

__all__ = ("TradeCreditPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class TradeCreditPayoff(BaseFinancingPayoff):
    """Deferred commercial payment ``P_invoice * (1 + r_credit * alpha_credit + r_overdue * alpha_overdue)``."""

    invoice_amount: Decimal | None = None
    invoice_amount_key: str | None = None
    credit_interest_rate: Decimal = _ZERO
    invoice_date: date | None = None
    due_date: date | None = None
    credit_accrual_fraction: Decimal | None = None
    # Optional contractual late-payment interest (never default probability / CVA)
    overdue_interest_rate: Decimal = _ZERO
    actual_payment_date: date | None = None
    overdue_accrual_fraction: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.invoice_amount is not None:
            ia = _exact_decimal(self.invoice_amount, "invoice_amount")
            if ia < _ZERO:
                raise ValueError("invoice_amount must be >= 0")
            object.__setattr__(self, "invoice_amount", ia)
        if self.invoice_amount_key is not None:
            object.__setattr__(self, "invoice_amount_key", _text(self.invoice_amount_key, "invoice_amount_key"))
        if self.invoice_amount is None and self.invoice_amount_key is None:
            raise ValueError("TradeCreditPayoff requires invoice_amount or invoice_amount_key")
        for attr in ("credit_interest_rate", "overdue_interest_rate", "overdue_accrual_fraction"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < _ZERO:
                raise ValueError(f"{attr} must be >= 0")
            object.__setattr__(self, attr, v)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        if self.invoice_amount_key is None:
            return ()
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:invoice_amount",
                dependency_kind="commercial_input",
                target_reference=self.invoice_amount_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        inv, ok_i = resolve_linear_input(
            context,
            self.invoice_amount_key,
            static_value=None if self.invoice_amount_key is not None else self.invoice_amount,
            is_parameter=True,
        )
        if not ok_i or inv is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.invoice_amount_key or "invoice_amount",),
            )

        if self.credit_accrual_fraction is not None or (self.invoice_date is not None and self.due_date is not None):
            alpha_c = resolve_accrual_fraction(
                start_date=self.invoice_date,
                end_date=self.due_date,
                day_count_convention=self.day_count_convention,
                explicit_accrual_fraction=self.credit_accrual_fraction,
            )
        else:
            alpha_c = _ZERO

        if self.actual_payment_date is not None and self.due_date is not None and self.actual_payment_date > self.due_date:
            alpha_o = resolve_accrual_fraction(
                start_date=self.due_date,
                end_date=self.actual_payment_date,
                day_count_convention=self.day_count_convention,
            )
        else:
            alpha_o = self.overdue_accrual_fraction

        credit_charge = inv * self.credit_interest_rate * alpha_c
        overdue_charge = inv * self.overdue_interest_rate * alpha_o
        total = inv + credit_charge + overdue_charge
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=inv * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"credit_charge={format(credit_charge.normalize(), 'f')}",
                f"overdue_charge={format(overdue_charge.normalize(), 'f')}",
            ),
        )
