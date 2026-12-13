"""Reusable contractual size, lot, and multiplier conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

__all__ = [
    "ContractSizeConvention",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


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


@dataclass(frozen=True, slots=True)
class ContractSizeConvention:
    """Reusable contractual unit size, multiplier, and lot-increment specification.

    Defines the commercial quantity represented by one contract without duplicating
    dimensional physics from ``commodex.core.units`` or full instrument definitions.
    """

    contract_size: Decimal
    unit: str
    contract_multiplier: Decimal = Decimal("1")
    lot_count_unit: str = "contract"
    minimum_contract_increment: Decimal = Decimal("1")
    allow_fractional_contracts: bool = False
    quantity_convention_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        size = _decimal(self.contract_size, "contract_size")
        if size <= 0:
            raise ValueError("contract_size must be positive")
        mult = _decimal(self.contract_multiplier, "contract_multiplier")
        if mult <= 0:
            raise ValueError("contract_multiplier must be positive")
        inc = _decimal(self.minimum_contract_increment, "minimum_contract_increment")
        if inc <= 0:
            raise ValueError("minimum_contract_increment must be positive")
        if type(self.allow_fractional_contracts) is not bool:
            raise TypeError("allow_fractional_contracts must be bool")
        if not self.allow_fractional_contracts and inc % 1 != 0:
            raise ValueError(
                "minimum_contract_increment must be an integer when allow_fractional_contracts is False"
            )
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "contract_size", size)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "contract_multiplier", mult)
        object.__setattr__(self, "lot_count_unit", _text(self.lot_count_unit, "lot_count_unit"))
        object.__setattr__(self, "minimum_contract_increment", inc)
        object.__setattr__(
            self,
            "quantity_convention_id",
            _opt_text(self.quantity_convention_id, "quantity_convention_id"),
        )

    @property
    def effective_unit_exposure(self) -> Decimal:
        """Total commodity exposure represented by one contract."""
        return self.contract_size * self.contract_multiplier

    def is_valid_contract_count(self, contracts: Decimal | int | str) -> bool:
        """Return whether ``contracts`` respects fractional and increment rules."""
        count = _decimal(contracts, "contracts")
        if count <= 0:
            return False
        if not self.allow_fractional_contracts and count % 1 != 0:
            return False
        return (count % self.minimum_contract_increment) == 0

    def notional_quantity(self, contracts: Decimal | int | str) -> Decimal:
        """Compute total commodity quantity for ``contracts`` using exact Decimal math."""
        count = _decimal(contracts, "contracts")
        if not self.is_valid_contract_count(count):
            raise ValueError(
                f"contracts={count} violates minimum_contract_increment={self.minimum_contract_increment}"
            )
        return count * self.effective_unit_exposure
