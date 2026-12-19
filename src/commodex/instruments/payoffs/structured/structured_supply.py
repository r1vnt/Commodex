"""Structured physical commodity supply agreement embedding price collar, sharing, or volume tiers (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value

__all__ = ("StructuredSupplyPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class StructuredSupplyPayoff(BaseStructuredPayoff):
    """Physical commodity supply with embedded structured pricing (collar, upside sharing, and differential)."""

    commodity_unit: str = "t"
    delivered_quantity_key: str
    benchmark_price_key: str
    price_floor: Decimal | None = None
    price_cap: Decimal | None = None
    upside_sharing_fraction: Decimal = _ZERO  # Fraction of (P_bench - price_cap) shared above cap
    downside_sharing_fraction: Decimal = _ZERO  # Fraction of (price_floor - P_bench) shared below floor
    fixed_differential: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        cu = _text(self.commodity_unit, "commodity_unit")
        validate_unit_string(cu)
        object.__setattr__(self, "commodity_unit", cu)
        object.__setattr__(self, "delivered_quantity_key", _text(self.delivered_quantity_key, "delivered_quantity_key"))
        object.__setattr__(self, "benchmark_price_key", _text(self.benchmark_price_key, "benchmark_price_key"))
        fl = _exact_decimal(self.price_floor, "price_floor") if self.price_floor is not None else None
        cp = _exact_decimal(self.price_cap, "price_cap") if self.price_cap is not None else None
        if fl is not None and cp is not None and fl > cp:
            raise ValueError("price_floor cannot exceed price_cap")
        object.__setattr__(self, "price_floor", fl)
        object.__setattr__(self, "price_cap", cp)
        for attr in ("upside_sharing_fraction", "downside_sharing_fraction"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < _ZERO or v > Decimal("1"):
                raise ValueError(f"{attr} must lie in [0, 1]")
            object.__setattr__(self, attr, v)
        object.__setattr__(self, "fixed_differential", _exact_decimal(self.fixed_differential, "fixed_differential"))

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.benchmark_price_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:quantity",
                dependency_kind="observable",
                target_reference=self.delivered_quantity_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:benchmark",
                dependency_kind="observable",
                target_reference=self.benchmark_price_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_structured_value(context, self.delivered_quantity_key)
        p_bench, ok_p = resolve_structured_value(context, self.benchmark_price_key)
        missing = [
            *([] if (ok_q and q is not None) else [self.delivered_quantity_key]),
            *([] if (ok_p and p_bench is not None) else [self.benchmark_price_key]),
        ]
        if missing or q is None or p_bench is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        base_px = p_bench + self.fixed_differential
        eff_px = base_px
        if self.price_cap is not None and base_px > self.price_cap:
            eff_px = self.price_cap + (base_px - self.price_cap) * self.upside_sharing_fraction
        elif self.price_floor is not None and base_px < self.price_floor:
            eff_px = self.price_floor - (self.price_floor - base_px) * self.downside_sharing_fraction

        invoice = q * eff_px
        signed = apply_rounding(
            invoice * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=signed,
            quantity=q * self.contract_multiplier,
            unit=self.commodity_unit,
            currency=self.currency,
            diagnostics=(
                f"benchmark_plus_diff={format(base_px.normalize(), 'f')}",
                f"effective_supply_price={format(eff_px.normalize(), 'f')}",
            ),
        )
