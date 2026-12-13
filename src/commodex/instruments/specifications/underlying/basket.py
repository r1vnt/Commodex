"""Weighted underlying observations. No index valuation is performed."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from ..quantity.validation import number
from .enums import ReferenceSelection, UnderlyingType

if TYPE_CHECKING:
    from .types import UnderlyingSpecification


@dataclass(frozen=True, slots=True)
class BasketLeg:
    underlying: UnderlyingSpecification
    weight: Decimal

    def __post_init__(self):
        from .types import UnderlyingSpecification

        if not isinstance(self.underlying, UnderlyingSpecification):
            raise TypeError("Expected UnderlyingSpecification")
        object.__setattr__(self, "weight", number(self.weight, "weight"))
        if not self.weight:
            raise ValueError("Zero-weight basket leg")


@dataclass(frozen=True, slots=True)
class BasketUnderlying:
    legs: tuple[BasketLeg, ...]
    underlying_type = UnderlyingType.BASKET
    selection = ReferenceSelection.BASKET

    def __post_init__(self):
        legs = tuple(self.legs)
        if not legs or not all(isinstance(leg, BasketLeg) for leg in legs):
            raise ValueError("Expected nonempty basket of BasketLeg records")
        object.__setattr__(self, "legs", legs)

    @property
    def components(self):
        return tuple(leg.underlying for leg in self.legs)
