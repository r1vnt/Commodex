"""Emissions / carbon compliance cost adjustment for industrial processing (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal

__all__ = (
    "EmissionsAdjustmentSpec",
    "evaluate_emissions_cost",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EmissionsAdjustmentSpec:
    """Carbon / emissions compliance cost ``Q_run * emissions_factor * (1 - free_alloc) * P_carbon``."""

    emissions_factor: Decimal  # tCO2e per run unit (e.g. 0.40 tCO2e/MWh)
    carbon_price_key: str | None = None
    fixed_carbon_price: Decimal | None = None
    free_allocation_fraction: Decimal = Decimal("0")  # Fraction of emissions covered by free allowances
    emissions_unit: str = "tCO2e"

    def __post_init__(self) -> None:
        ef = _exact_decimal(self.emissions_factor, "emissions_factor")
        if ef < Decimal("0"):
            raise ValueError("emissions_factor must be >= 0")
        object.__setattr__(self, "emissions_factor", ef)
        if self.carbon_price_key is not None:
            object.__setattr__(self, "carbon_price_key", _text(self.carbon_price_key, "carbon_price_key"))
        if self.fixed_carbon_price is not None:
            object.__setattr__(self, "fixed_carbon_price", _exact_decimal(self.fixed_carbon_price, "fixed_carbon_price"))
        if self.carbon_price_key is None and self.fixed_carbon_price is None:
            raise ValueError("EmissionsAdjustmentSpec requires carbon_price_key or fixed_carbon_price")
        fa = _exact_decimal(self.free_allocation_fraction, "free_allocation_fraction")
        if fa < Decimal("0") or fa > Decimal("1"):
            raise ValueError("free_allocation_fraction must lie in [0, 1]")
        object.__setattr__(self, "free_allocation_fraction", fa)
        object.__setattr__(self, "emissions_unit", _text(self.emissions_unit, "emissions_unit"))


def evaluate_emissions_cost(
    run_quantity: Decimal,
    spec: EmissionsAdjustmentSpec | None,
    context: Any,
) -> tuple[Decimal | None, Decimal, tuple[str, ...]]:
    """Return ``(emissions_cost, net_emissions_quantity, missing_keys)``."""
    if spec is None:
        return Decimal("0"), Decimal("0"), ()
    rq = _exact_decimal(run_quantity, "run_quantity")
    net_em = rq * spec.emissions_factor * (Decimal("1") - spec.free_allocation_fraction)
    if net_em == Decimal("0"):
        return Decimal("0"), Decimal("0"), ()
    cp, ok = resolve_linear_input(context, spec.carbon_price_key, static_value=spec.fixed_carbon_price, is_parameter=True)
    if not ok or cp is None:
        return None, net_em, (spec.carbon_price_key or "carbon_price",)
    return net_em * cp, net_em, ()
