"""Bunker adjustment factor (BAF) / marine fuel-price escalation payoff (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...observables.logistics.types import BunkerFuelGrade
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFreightPayoff, FreightQuantityBasis

__all__ = (
    "BunkerAdjustmentMode",
    "BunkerAdjustmentPayoff",
)


class BunkerAdjustmentMode(StrEnum):
    """Basis on which bunker fuel price deviations map into freight surcharges/rebates."""

    CONSUMPTION_BASED = "consumption_based"  # Q_bunker * (P_bunker - P_base)
    PER_CARGO_UNIT = "per_cargo_unit"  # Q_cargo * intensity * (P_bunker - P_base)


@dataclass(frozen=True, kw_only=True)
class BunkerAdjustmentPayoff(BaseFreightPayoff):
    """Marine fuel-price adjustment (BAF) with optional deadband threshold and surcharge-only floor."""

    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.TONNES
    quantity_unit: str = "t"
    adjustment_mode: BunkerAdjustmentMode = BunkerAdjustmentMode.CONSUMPTION_BASED
    fuel_grade: BunkerFuelGrade = BunkerFuelGrade.VLSFO
    bunker_price_key: str
    base_bunker_price: Decimal
    quantity: Decimal | None = None  # Bunker tonnes (CONSUMPTION_BASED) or cargo tonnes (PER_CARGO_UNIT)
    quantity_key: str | None = None
    bunker_intensity: Decimal = Decimal("1")  # Bunker tonnes per cargo unit (used in PER_CARGO_UNIT)
    deadband: Decimal = Decimal("0")  # No BAF triggered if |P_bunker - P_base| <= deadband
    surcharge_only: bool = False  # If True, floors negative fuel rebate at 0

    def __post_init__(self) -> None:
        super().__post_init__()
        am = (
            self.adjustment_mode
            if isinstance(self.adjustment_mode, BunkerAdjustmentMode)
            else BunkerAdjustmentMode(str(self.adjustment_mode))
        )
        object.__setattr__(self, "adjustment_mode", am)
        fg = (
            self.fuel_grade
            if isinstance(self.fuel_grade, BunkerFuelGrade)
            else BunkerFuelGrade(str(self.fuel_grade))
        )
        object.__setattr__(self, "fuel_grade", fg)
        object.__setattr__(self, "bunker_price_key", _text(self.bunker_price_key, "bunker_price_key"))
        bbp = _exact_decimal(self.base_bunker_price, "base_bunker_price")
        if bbp < Decimal("0"):
            raise ValueError("base_bunker_price must be >= 0")
        object.__setattr__(self, "base_bunker_price", bbp)
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError("quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        if self.quantity is None and self.quantity_key is None:
            raise ValueError("BunkerAdjustmentPayoff requires quantity or quantity_key")
        bi = _exact_decimal(self.bunker_intensity, "bunker_intensity")
        if bi < Decimal("0"):
            raise ValueError("bunker_intensity must be >= 0")
        object.__setattr__(self, "bunker_intensity", bi)
        db = _exact_decimal(self.deadband, "deadband")
        if db < Decimal("0"):
            raise ValueError("deadband must be >= 0")
        object.__setattr__(self, "deadband", db)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.bunker_price_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:bunker_price",
                dependency_kind="observable",
                target_reference=self.bunker_price_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        p_bunk, ok_p = resolve_linear_input(context, self.bunker_price_key)
        q, ok_q = resolve_linear_input(
            context,
            self.quantity_key,
            static_value=None if self.quantity_key is not None else self.quantity,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_p and p_bunk is not None) else [self.bunker_price_key]),
            *([] if (ok_q and q is not None) else [self.quantity_key or "quantity"]),
        ]
        if missing or p_bunk is None or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        diff = p_bunk - self.base_bunker_price
        if abs(diff) <= self.deadband:
            eff_diff = Decimal("0")
        else:
            eff_diff = diff
        if self.surcharge_only and eff_diff < Decimal("0"):
            eff_diff = Decimal("0")

        effective_bunker_qty = (
            q if self.adjustment_mode is BunkerAdjustmentMode.CONSUMPTION_BASED else q * self.bunker_intensity
        )
        amt = effective_bunker_qty * eff_diff
        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=effective_bunker_qty * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"fuel_grade={self.fuel_grade.value}",
                f"bunker_price_diff={format(eff_diff.normalize(), 'f')}",
            ),
        )
