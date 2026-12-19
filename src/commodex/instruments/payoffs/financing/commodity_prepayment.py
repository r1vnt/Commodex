"""Prepaid forward / commodity prepayment facility payoff (Section 26.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff

__all__ = ("CommodityPrepaymentPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class CommodityPrepaymentPayoff(BaseFinancingPayoff):
    """Prepaid commodity supply obligation following advance funding.

    Evaluates delivery credit ``Q_delivered * (P_ref * (1 - discount) or P_fixed)`` against the
    scheduled repayment tranche ``scheduled_repayment_amount``, reporting any cash true-up or shortfall.
    """

    commodity_unit: str = "t"
    delivered_quantity_key: str
    scheduled_repayment_amount: Decimal  # Cash value of prepayment tranche due this period
    reference_price_key: str | None = None
    fixed_delivery_price: Decimal | None = None
    prepayment_discount_fraction: Decimal = _ZERO  # Discount applied to floating reference price
    cash_true_up_shortfall: bool = True  # True = borrower settles shortfall in cash

    def __post_init__(self) -> None:
        super().__post_init__()
        cu = _text(self.commodity_unit, "commodity_unit")
        validate_unit_string(cu)
        object.__setattr__(self, "commodity_unit", cu)
        object.__setattr__(self, "delivered_quantity_key", _text(self.delivered_quantity_key, "delivered_quantity_key"))
        sra = _exact_decimal(self.scheduled_repayment_amount, "scheduled_repayment_amount")
        if sra < _ZERO:
            raise ValueError("scheduled_repayment_amount must be >= 0")
        object.__setattr__(self, "scheduled_repayment_amount", sra)
        if self.reference_price_key is not None:
            object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        if self.fixed_delivery_price is not None:
            fp = _exact_decimal(self.fixed_delivery_price, "fixed_delivery_price")
            if fp <= _ZERO:
                raise ValueError("fixed_delivery_price must be > 0")
            object.__setattr__(self, "fixed_delivery_price", fp)
        if self.reference_price_key is None and self.fixed_delivery_price is None:
            raise ValueError("CommodityPrepaymentPayoff requires reference_price_key or fixed_delivery_price")
        disc = _exact_decimal(self.prepayment_discount_fraction, "prepayment_discount_fraction")
        if disc < _ZERO or disc >= Decimal("1"):
            raise ValueError("prepayment_discount_fraction must lie in [0, 1)")
        object.__setattr__(self, "prepayment_discount_fraction", disc)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:delivered_quantity",
                dependency_kind="observable",
                target_reference=self.delivered_quantity_key,
            )
        ]
        if self.reference_price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:reference_price",
                    dependency_kind="observable",
                    target_reference=self.reference_price_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_del, ok_q = resolve_linear_input(context, self.delivered_quantity_key)
        px, ok_p = resolve_linear_input(
            context,
            self.reference_price_key,
            static_value=None if self.reference_price_key is not None else self.fixed_delivery_price,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_q and q_del is not None) else [self.delivered_quantity_key]),
            *([] if (ok_p and px is not None) else [self.reference_price_key or "delivery_price"]),
        ]
        if missing or q_del is None or px is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        effective_px = px * (Decimal("1") - self.prepayment_discount_fraction) if self.reference_price_key is not None else px
        delivery_value = q_del * effective_px
        shortfall = max(self.scheduled_repayment_amount - delivery_value, _ZERO)
        excess = max(delivery_value - self.scheduled_repayment_amount, _ZERO)
        # Net cash settlement owed to lender/offtaker (+shortfall if true-up, -excess if refunded)
        cash_balance = (shortfall if self.cash_true_up_shortfall else _ZERO) - excess
        signed = apply_rounding(
            cash_balance * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=signed,
            quantity=q_del * self.contract_multiplier,
            unit=self.commodity_unit,
            currency=self.currency,
            diagnostics=(
                f"delivery_value={format(delivery_value.normalize(), 'f')}",
                f"repayment_shortfall={format(shortfall.normalize(), 'f')}",
                f"excess_delivery_credit={format(excess.normalize(), 'f')}",
            ),
        )
