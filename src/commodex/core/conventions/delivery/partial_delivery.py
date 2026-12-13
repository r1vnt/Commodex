"""Contractual rules governing partial delivery performance."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

__all__ = [
    "PartialDeliveryConvention",
    "validate_partial_delivery",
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


def _decimal(value: object, name: str, *, allow_zero: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if result < 0 or (not allow_zero and result == 0):
        raise ValueError(f"{name} must be positive")
    return result


@dataclass(frozen=True, slots=True)
class PartialDeliveryConvention:
    """Specifies whether and under what constraints partial delivery is permitted."""

    allowed: bool = False
    min_tranche_quantity: Decimal | None = None
    max_tranches: int | None = None
    quantity_unit: str | None = None
    pro_rata_invoicing: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        if type(self.allowed) is not bool:
            raise TypeError("allowed must be a bool")
        if self.min_tranche_quantity is not None:
            object.__setattr__(
                self, "min_tranche_quantity", _decimal(self.min_tranche_quantity, "min_tranche_quantity")
            )
            if not self.allowed:
                raise ValueError("min_tranche_quantity requires allowed=True")
        if self.max_tranches is not None:
            if isinstance(self.max_tranches, bool) or not isinstance(self.max_tranches, int) or self.max_tranches < 2:
                raise ValueError("max_tranches must be an integer >= 2 when specified")
            if not self.allowed:
                raise ValueError("max_tranches requires allowed=True")
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        if type(self.pro_rata_invoicing) is not bool:
            raise TypeError("pro_rata_invoicing must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def validate_partial_delivery(
    convention: PartialDeliveryConvention,
    tranche_quantities: Iterable[Decimal | int],
) -> None:
    """Validate a sequence of delivery tranche quantities against ``convention``."""
    if not isinstance(convention, PartialDeliveryConvention):
        raise TypeError("convention must be a PartialDeliveryConvention")
    tranches = tuple(_decimal(q, "tranche_quantity") for q in tranche_quantities)
    if not tranches:
        raise ValueError("At least one delivery tranche is required")
    if len(tranches) > 1 and not convention.allowed:
        raise ValueError("Partial delivery is prohibited by convention")
    if convention.max_tranches is not None and len(tranches) > convention.max_tranches:
        raise ValueError(
            f"Number of tranches {len(tranches)} exceeds max_tranches={convention.max_tranches}"
        )
    if convention.min_tranche_quantity is not None:
        for q in tranches:
            if q < convention.min_tranche_quantity:
                raise ValueError(
                    f"Tranche quantity {q} is below min_tranche_quantity="
                    f"{convention.min_tranche_quantity}"
                )
