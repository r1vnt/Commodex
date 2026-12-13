"""Contractual rules governing partial quantities and fractional contract allocations."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

__all__ = [
    "PartialQuantityRule",
    "validate_partial_allocation",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if result <= 0:
        raise ValueError(f"{name} must be strictly positive")
    return result


@dataclass(frozen=True, slots=True)
class PartialQuantityRule:
    """Rules governing whether contracted quantity may be split into partial allocations."""

    allow_partial: bool = False
    allow_fractional_units: bool = False
    min_partial_quantity: Decimal | None = None
    partial_increment: Decimal | None = None
    quantity_unit: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        if type(self.allow_partial) is not bool:
            raise TypeError("allow_partial must be a bool")
        if type(self.allow_fractional_units) is not bool:
            raise TypeError("allow_fractional_units must be a bool")
        if self.min_partial_quantity is not None:
            object.__setattr__(
                self, "min_partial_quantity", _decimal(self.min_partial_quantity, "min_partial_quantity")
            )
            if not self.allow_partial:
                raise ValueError("min_partial_quantity requires allow_partial=True")
        if self.partial_increment is not None:
            object.__setattr__(
                self, "partial_increment", _decimal(self.partial_increment, "partial_increment")
            )
            if not self.allow_partial:
                raise ValueError("partial_increment requires allow_partial=True")
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def validate_partial_allocation(
    rule: PartialQuantityRule,
    partial_quantities: Iterable[Decimal | int],
) -> None:
    """Validate partial quantity allocations against ``rule``."""
    if not isinstance(rule, PartialQuantityRule):
        raise TypeError("rule must be a PartialQuantityRule")
    parts = tuple(_decimal(q, "partial_quantity") for q in partial_quantities)
    if not parts:
        raise ValueError("At least one quantity allocation is required")
    if len(parts) > 1 and not rule.allow_partial:
        raise ValueError("Partial quantity allocation is not permitted by convention")
    for q in parts:
        if not rule.allow_fractional_units and q != q.to_integral_value():
            raise ValueError(f"Fractional quantity {q} is not permitted")
        if rule.min_partial_quantity is not None and q < rule.min_partial_quantity:
            raise ValueError(
                f"Partial quantity {q} is below min_partial_quantity {rule.min_partial_quantity}"
            )
        if rule.partial_increment is not None:
            if Fraction(q) % Fraction(rule.partial_increment) != 0:
                raise ValueError(
                    f"Partial quantity {q} is not a multiple of partial_increment "
                    f"{rule.partial_increment}"
                )
