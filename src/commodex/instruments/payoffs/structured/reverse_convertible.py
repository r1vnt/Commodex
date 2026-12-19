"""Commodity Reverse Convertible note (coupon + short put / knock-in put with cash or physical conversion) (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value

__all__ = ("ReverseConvertiblePayoff",)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, kw_only=True)
class ReverseConvertiblePayoff(BaseStructuredPayoff):
    """Reverse convertible: fixed coupon + principal, converting to commodity exposure if ``S_T < strike`` (or knock-in)."""

    underlying_key: str
    strike_price: Decimal
    coupon_rate: Decimal
    knock_in_barrier: Decimal | None = None  # Optional barrier (if None, standard European reverse convertible)
    knock_in_triggered_key: str | None = None  # Optional externally monitored path knock-in flag
    physical_conversion: bool = False  # True -> COMPOSITE delivering notional/strike units + coupon cash

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "underlying_key", _text(self.underlying_key, "underlying_key"))
        sp = _exact_decimal(self.strike_price, "strike_price")
        cr = _exact_decimal(self.coupon_rate, "coupon_rate")
        if sp <= _ZERO or cr < _ZERO:
            raise ValueError("strike_price must be > 0 and coupon_rate must be >= 0")
        object.__setattr__(self, "strike_price", sp)
        object.__setattr__(self, "coupon_rate", cr)
        if self.knock_in_barrier is not None:
            kb = _exact_decimal(self.knock_in_barrier, "knock_in_barrier")
            if kb < _ZERO:
                raise ValueError("knock_in_barrier must be >= 0")
            object.__setattr__(self, "knock_in_barrier", kb)
        if self.knock_in_triggered_key is not None:
            object.__setattr__(self, "knock_in_triggered_key", _text(self.knock_in_triggered_key, "knock_in_triggered_key"))

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.underlying_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:underlying",
                dependency_kind="observable",
                target_reference=self.underlying_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        spot, ok = resolve_structured_value(context, self.underlying_key)
        if not ok or spot is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.underlying_key,),
            )

        coupon_cash = self.notional * self.coupon_rate
        ki_hit = True
        if self.knock_in_barrier is not None:
            ki_hit = spot < self.knock_in_barrier
        converted = ki_hit and (spot < self.strike_price)

        if converted and self.physical_conversion:
            conv_qty = (self.notional / self.strike_price) * self.contract_multiplier
            signed_coupon = apply_rounding(
                coupon_cash * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=signed_coupon,
                quantity=conv_qty,
                currency=self.currency,
                unit=self.currency,
                diagnostics=(
                    "converted_to_physical=True",
                    f"conversion_quantity={format(conv_qty.normalize(), 'f')}",
                ),
            )

        principal_red = self.notional * (spot / self.strike_price) if converted else self.notional
        total = principal_red + coupon_cash
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"converted={converted}",
                f"coupon_cash={format(coupon_cash.normalize(), 'f')}",
            ),
        )
