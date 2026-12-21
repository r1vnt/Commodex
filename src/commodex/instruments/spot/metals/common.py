"""Shared validation for externally specified metal products."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.units import Q_
from ...cashflows.money import _exact_decimal
from ..contracts.commodity import CommoditySpot
from ..exceptions import SpotValidationError


def fraction(value, name):
    result = _exact_decimal(value, name)
    if not 0 <= result <= 1:
        raise SpotValidationError(f"{name} must be a fraction between zero and one")
    return result


def positive(value, name):
    result = _exact_decimal(value, name)
    if result <= 0:
        raise SpotValidationError(f"{name} must be positive")
    return result


@dataclass(frozen=True, slots=True, kw_only=True)
class MetalSpot(CommoditySpot):
    """Common contract, eligible grades, quantity tolerances and pricing references."""

    def __post_init__(self):
        CommoditySpot.__post_init__(self)
        self.require_price_basis("kg")


@dataclass(frozen=True, slots=True)
class MetalMass:
    amount: Decimal
    unit: str

    def __post_init__(self):
        object.__setattr__(self, "amount", positive(self.amount, "mass"))
        if not self.quantity.is_compatible_with("kg"):
            raise SpotValidationError("Expected mass units")

    @property
    def quantity(self):
        return Q_(self.amount, self.unit)
