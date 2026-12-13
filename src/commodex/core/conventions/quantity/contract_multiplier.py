"""Contract exposure multiplier conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

__all__ = ["ContractMultiplierRule"]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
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
class ContractMultiplierRule:
    """Exposure multiplier linking contract count to underlying economic exposure."""

    multiplier: Decimal
    quantity_unit: str | None = None
    price_unit: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "multiplier",
            _decimal(self.multiplier, "multiplier", allow_negative=False, allow_zero=False),
        )
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def exposure_quantity(self, contracts: Decimal | int) -> Decimal:
        """Return signed or unsigned underlying exposure ``contracts * multiplier``."""
        return _decimal(contracts, "contracts") * self.multiplier

    def notional_value(self, contracts: Decimal | int, unit_price: Decimal | int) -> Decimal:
        """Compute contract notional ``contracts * multiplier * unit_price``."""
        return self.exposure_quantity(contracts) * _decimal(unit_price, "unit_price")
