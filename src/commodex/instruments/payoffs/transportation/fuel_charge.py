"""Pipeline/transport compressor fuel retainage and fuel-charge payoff (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseTransportationPayoff

__all__ = ("TransportFuelChargePayoff",)


@dataclass(frozen=True, kw_only=True)
class TransportFuelChargePayoff(BaseTransportationPayoff):
    """Pipeline compressor fuel charge: in-kind fuel volume ``Q_fuel = phi * Q_shipped`` or cash-billed."""

    shipped_quantity_key: str
    fuel_retainage_rate: Decimal  # Fraction phi in [0, 1)
    fuel_price_key: str | None = None
    fixed_fuel_price: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "shipped_quantity_key", _text(self.shipped_quantity_key, "shipped_quantity_key"))
        fr = _exact_decimal(self.fuel_retainage_rate, "fuel_retainage_rate")
        if fr < Decimal("0") or fr >= Decimal("1"):
            raise ValueError("fuel_retainage_rate must lie in [0, 1)")
        object.__setattr__(self, "fuel_retainage_rate", fr)
        if self.fuel_price_key is not None:
            object.__setattr__(self, "fuel_price_key", _text(self.fuel_price_key, "fuel_price_key"))
        if self.fixed_fuel_price is not None:
            object.__setattr__(self, "fixed_fuel_price", _exact_decimal(self.fixed_fuel_price, "fixed_fuel_price"))

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_ship, ok_q = resolve_linear_input(context, self.shipped_quantity_key)
        if not ok_q or q_ship is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.QUANTITY if (self.fuel_price_key is None and self.fixed_fuel_price is None) else PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unit=self.quantity_unit,
                unresolved_requirements=(self.shipped_quantity_key,),
            )

        q_fuel = q_ship * self.fuel_retainage_rate
        if self.fuel_price_key is None and self.fixed_fuel_price is None:
            # Pure in-kind fuel retainage volume
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=eval_mode,
                value=None,
                quantity=q_fuel * self.contract_multiplier,
                unit=self.quantity_unit,
                currency=self.currency,
                diagnostics=(f"fuel_in_kind_quantity={format(q_fuel.normalize(), 'f')}",),
            )

        fp, ok_p = resolve_linear_input(context, self.fuel_price_key, static_value=self.fixed_fuel_price, is_parameter=True)
        if not ok_p or fp is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                quantity=q_fuel * self.contract_multiplier,
                currency=self.currency,
                unresolved_requirements=(self.fuel_price_key or "fuel_price",),
            )

        signed = apply_rounding(
            q_fuel * fp * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=q_fuel * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"fuel_quantity={format(q_fuel.normalize(), 'f')}",),
        )
