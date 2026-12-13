"""Contractual lot size conventions (quantity represented by one standardised contract)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

__all__ = ["LotSizeRule"]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = False,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


@dataclass(frozen=True, slots=True)
class LotSizeRule:
    """Quantity represented by one standardised futures or exchange contract lot."""

    lot_size: Decimal
    quantity_unit: str
    commodity_id: str | None = None
    allow_fractional_lots: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "lot_size", _decimal(self.lot_size, "lot_size", allow_negative=False, allow_zero=False)
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "commodity_id", _opt_text(self.commodity_id, "commodity_id"))
        if type(self.allow_fractional_lots) is not bool:
            raise TypeError("allow_fractional_lots must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def lots_to_quantity(self, lots: Decimal | int) -> Decimal:
        """Convert a number of contracts/lots into commercial quantity."""
        n = _decimal(lots, "lots", allow_negative=False)
        if not self.allow_fractional_lots and n != n.to_integral_value():
            raise ValueError(f"Fractional lot count {n} is not permitted by this lot size rule")
        return n * self.lot_size

    def quantity_to_lots(self, quantity: Decimal | int) -> Decimal:
        """Express a commercial quantity in contract lots."""
        q = _decimal(quantity, "quantity", allow_negative=False)
        ratio = Fraction(q) / Fraction(self.lot_size)
        if not self.allow_fractional_lots and ratio.denominator != 1:
            raise ValueError(
                f"Quantity {q} {self.quantity_unit} is not an integer multiple of lot size {self.lot_size}"
            )
        return Decimal(ratio.numerator) / Decimal(ratio.denominator)

    def is_whole_lot(self, quantity: Decimal | int) -> bool:
        """Return ``True`` when ``quantity`` is an exact integer multiple of ``lot_size``."""
        q = _decimal(quantity, "quantity", allow_negative=False)
        return Fraction(q) % Fraction(self.lot_size) == 0
