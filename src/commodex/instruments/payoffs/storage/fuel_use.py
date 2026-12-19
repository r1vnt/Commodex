"""Fuel consumption conventions (compressor/auxiliary fuel in-kind or cash-billed) (Section 21.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ..primitives.types import _exact_decimal

__all__ = (
    "FuelUseMode",
    "FuelUseSpec",
    "FuelUseOutcome",
    "compute_fuel_use",
)


class FuelUseMode(StrEnum):
    """How storage operational fuel consumption is settled."""

    IN_KIND_INVENTORY = "in_kind_inventory"  # Deducted directly from stored inventory
    IN_KIND_EXTERNAL = "in_kind_external"  # Supplied separately by storage user
    CASH_BILLED = "cash_billed"  # Charged monetarily at fuel_price_per_unit


@dataclass(frozen=True, slots=True, kw_only=True)
class FuelUseSpec:
    """Proportional compressor / handling fuel rates on injection and withdrawal volumes."""

    injection_fuel_rate: Decimal = Decimal("0")  # Fraction of q_in consumed as fuel
    withdrawal_fuel_rate: Decimal = Decimal("0")  # Fraction of q_out consumed as fuel
    mode: FuelUseMode = FuelUseMode.IN_KIND_INVENTORY
    cash_rate_per_unit: Decimal = Decimal("0")  # Used when mode=CASH_BILLED

    def __post_init__(self) -> None:
        ifr = _exact_decimal(self.injection_fuel_rate, "injection_fuel_rate")
        wfr = _exact_decimal(self.withdrawal_fuel_rate, "withdrawal_fuel_rate")
        if ifr < Decimal("0") or ifr >= Decimal("1"):
            raise ValueError(f"injection_fuel_rate must lie in [0, 1) (got {ifr})")
        if wfr < Decimal("0") or wfr >= Decimal("1"):
            raise ValueError(f"withdrawal_fuel_rate must lie in [0, 1) (got {wfr})")
        object.__setattr__(self, "injection_fuel_rate", ifr)
        object.__setattr__(self, "withdrawal_fuel_rate", wfr)
        m = self.mode if isinstance(self.mode, FuelUseMode) else FuelUseMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        cr = _exact_decimal(self.cash_rate_per_unit, "cash_rate_per_unit")
        if cr < Decimal("0"):
            raise ValueError("cash_rate_per_unit must be >= 0")
        object.__setattr__(self, "cash_rate_per_unit", cr)


@dataclass(frozen=True, slots=True, kw_only=True)
class FuelUseOutcome:
    """Computed fuel quantity and cash charge for one period."""

    fuel_quantity: Decimal
    inventory_deduction: Decimal
    cash_charge: Decimal


def compute_fuel_use(
    q_in: Decimal,
    q_out: Decimal,
    spec: FuelUseSpec | None,
    *,
    fuel_price_override: Decimal | None = None,
) -> FuelUseOutcome:
    """Compute operational fuel quantity, inventory deduction, and cash fee for ``(q_in, q_out)``."""
    if spec is None:
        return FuelUseOutcome(fuel_quantity=Decimal("0"), inventory_deduction=Decimal("0"), cash_charge=Decimal("0"))
    qi = _exact_decimal(q_in, "q_in")
    qo = _exact_decimal(q_out, "q_out")
    fuel_qty = qi * spec.injection_fuel_rate + qo * spec.withdrawal_fuel_rate
    if spec.mode is FuelUseMode.IN_KIND_INVENTORY:
        return FuelUseOutcome(fuel_quantity=fuel_qty, inventory_deduction=fuel_qty, cash_charge=Decimal("0"))
    if spec.mode is FuelUseMode.CASH_BILLED:
        px = _exact_decimal(fuel_price_override, "fuel_price_override") if fuel_price_override is not None else spec.cash_rate_per_unit
        return FuelUseOutcome(fuel_quantity=fuel_qty, inventory_deduction=Decimal("0"), cash_charge=fuel_qty * px)
    return FuelUseOutcome(fuel_quantity=fuel_qty, inventory_deduction=Decimal("0"), cash_charge=Decimal("0"))
