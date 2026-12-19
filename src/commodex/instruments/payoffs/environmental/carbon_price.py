"""Carbon price difference payoff — linear or optional financial settlement bound to a scheme (Section 25.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.environmental.carbon_prices import CarbonPriceObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import BaseEnvironmentalPayoff, EnvironmentalUnitIdentity, resolve_environmental_object

__all__ = ("CarbonPricePayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class CarbonPricePayoff(BaseEnvironmentalPayoff):
    """Financial carbon price difference ``Q * (P_carbon - K)`` or option ``Q * max(±(P_carbon - K), 0)``."""

    entitlement_identity: EnvironmentalUnitIdentity
    carbon_price_key: str
    strike_price: Decimal
    quantity: Decimal | None = Decimal("1")
    quantity_key: str | None = None
    option_type: PayoffRight | None = None  # None = linear forward/swap; CALL/PUT = carbon option

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.entitlement_identity, EnvironmentalUnitIdentity):
            raise TypeError("CarbonPricePayoff requires an explicit EnvironmentalUnitIdentity")
        object.__setattr__(self, "carbon_price_key", _text(self.carbon_price_key, "carbon_price_key"))
        object.__setattr__(self, "strike_price", _exact_decimal(self.strike_price, "strike_price"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < _ZERO:
                raise ValueError("quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        if self.quantity is None and self.quantity_key is None:
            raise ValueError("CarbonPricePayoff requires quantity or quantity_key")
        if self.option_type is not None:
            ot = self.option_type if isinstance(self.option_type, PayoffRight) else PayoffRight(str(self.option_type))
            object.__setattr__(self, "option_type", ot)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.carbon_price_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:carbon_price",
                dependency_kind="environmental_observable",
                target_reference=self.carbon_price_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        raw_px, ok_raw = resolve_environmental_object(context, self.carbon_price_key)
        px: Decimal | None = None
        if ok_raw and isinstance(raw_px, CarbonPriceObservation):
            if raw_px.currency != self.currency:
                raise ValueError(f"CarbonPriceObservation currency {raw_px.currency!r} != {self.currency!r}")
            if raw_px.scheme_reference and raw_px.scheme_reference != self.entitlement_identity.scheme_id:
                raise ValueError(
                    f"CarbonPriceObservation scheme {raw_px.scheme_reference!r} != {self.entitlement_identity.scheme_id!r}"
                )
            px = raw_px.price
        else:
            px, ok_p = resolve_linear_input(context, self.carbon_price_key)
            if not ok_p:
                px = None

        q, ok_q = resolve_linear_input(
            context,
            self.quantity_key,
            static_value=None if self.quantity_key is not None else self.quantity,
            is_parameter=True,
        )
        missing = [
            *([] if px is not None else [self.carbon_price_key]),
            *([] if (ok_q and q is not None) else [self.quantity_key or "quantity"]),
        ]
        if missing or px is None or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        if self.option_type is None:
            per_unit = px - self.strike_price
        elif self.option_type is PayoffRight.CALL:
            per_unit = call_intrinsic_per_unit(px, self.strike_price)
        else:
            per_unit = put_intrinsic_per_unit(px, self.strike_price)

        signed = apply_rounding(
            q * per_unit * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=q * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"scheme={self.entitlement_identity.canonical_label}",
                f"carbon_price={format(px.normalize(), 'f')}",
            ),
        )
