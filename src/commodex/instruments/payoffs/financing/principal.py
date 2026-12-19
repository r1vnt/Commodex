"""Principal drawdown, scheduled amortisation, bullet repayment, and prepayment fee payoff (Section 26)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff

__all__ = (
    "PrincipalFlowKind",
    "PrincipalPayoff",
)

_ZERO = Decimal("0")


class PrincipalFlowKind(StrEnum):
    """Direction/nature of a principal cash flow."""

    DRAWDOWN = "drawdown"  # Lender disburses principal (-P for lender/HOLDER)
    REPAYMENT = "repayment"  # Borrower repays principal (+P for lender/HOLDER)
    AMORTISATION = "amortisation"
    PREPAYMENT = "prepayment"


@dataclass(frozen=True, kw_only=True)
class PrincipalPayoff(BaseFinancingPayoff):
    """Contractual principal cash flow with optional prepayment fee rate."""

    flow_kind: PrincipalFlowKind = PrincipalFlowKind.REPAYMENT
    principal_amount: Decimal | None = None
    principal_amount_key: str | None = None
    prepayment_fee_rate: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        fk = self.flow_kind if isinstance(self.flow_kind, PrincipalFlowKind) else PrincipalFlowKind(str(self.flow_kind))
        object.__setattr__(self, "flow_kind", fk)
        if self.principal_amount is not None:
            pa = _exact_decimal(self.principal_amount, "principal_amount")
            if pa < _ZERO:
                raise ValueError("principal_amount must be >= 0")
            object.__setattr__(self, "principal_amount", pa)
        if self.principal_amount_key is not None:
            object.__setattr__(self, "principal_amount_key", _text(self.principal_amount_key, "principal_amount_key"))
        if self.principal_amount is None and self.principal_amount_key is None:
            raise ValueError("PrincipalPayoff requires principal_amount or principal_amount_key")
        pfr = _exact_decimal(self.prepayment_fee_rate, "prepayment_fee_rate")
        if pfr < _ZERO:
            raise ValueError("prepayment_fee_rate must be >= 0")
        object.__setattr__(self, "prepayment_fee_rate", pfr)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        if self.principal_amount_key is None:
            return ()
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:principal",
                dependency_kind="financing_input",
                target_reference=self.principal_amount_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        p, ok = resolve_linear_input(
            context,
            self.principal_amount_key,
            static_value=None if self.principal_amount_key is not None else self.principal_amount,
            is_parameter=True,
        )
        if not ok or p is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.principal_amount_key or "principal_amount",),
            )
        fee = p * self.prepayment_fee_rate if self.flow_kind is PrincipalFlowKind.PREPAYMENT else _ZERO
        flow_sign = Decimal("-1") if self.flow_kind is PrincipalFlowKind.DRAWDOWN else Decimal("1")
        raw = flow_sign * (p + fee)
        signed = apply_rounding(
            raw * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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
            diagnostics=(f"flow_kind={self.flow_kind.value}",),
        )
