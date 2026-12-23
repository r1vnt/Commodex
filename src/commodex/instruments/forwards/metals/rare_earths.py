"""Rare earth forwards: element or oxide basis, concentration and purity.

The contractual reporting basis (:class:`RareEarthBasis`, reused from Spot)
is kept: an oxide-basis contract is settled on contained oxide, an element
basis on contained element, and total rare earth oxides (TREO) on the sum.
Converting between oxide and element uses a supplied factor.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.metals.rare_earths import RareEarthBasis
from ..commodity import fraction
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import MetalDeliveryTerms, MetalForward

__all__ = ["RareEarthBasis", "RareEarthForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class RareEarthForward(MetalForward):
    basis: RareEarthBasis
    component: str | None
    minimum_concentration: Decimal
    minimum_purity: Decimal | None = None
    element_per_oxide: Decimal | None = None
    delivery: MetalDeliveryTerms | None = None

    def __post_init__(self):
        MetalForward.__post_init__(self)
        object.__setattr__(self, "basis", RareEarthBasis(self.basis))
        if (self.basis is RareEarthBasis.TOTAL_OXIDES) == (self.component is not None):
            raise ForwardValidationError("Name the element or oxide, except for a total-oxides basis")
        if self.component is not None:
            _text(self.component, "rare earth component")
        object.__setattr__(self, "minimum_concentration", fraction(self.minimum_concentration, "concentration"))
        if self.minimum_purity is not None:
            object.__setattr__(self, "minimum_purity", fraction(self.minimum_purity, "purity"))
        if self.element_per_oxide is not None:
            factor = fraction(self.element_per_oxide, "element per oxide")
            if factor == 0:
                raise ForwardValidationError("The element-per-oxide factor must be positive")
            object.__setattr__(self, "element_per_oxide", factor)
        if self.delivery is not None and not isinstance(self.delivery, MetalDeliveryTerms):
            raise ForwardValidationError("Expected metal delivery terms")

    def contained(self, material: QuantityAmount, concentration) -> QuantityAmount:
        """Contained quantity on the contract basis, from a measured concentration on that basis."""
        measured = fraction(concentration, "concentration")
        if measured < self.minimum_concentration:
            raise ForwardValidationError(f"Concentration {measured} is below {self.minimum_concentration}")
        return material.scaled(measured)

    def oxide_to_element(self, oxide: QuantityAmount) -> QuantityAmount:
        if self.element_per_oxide is None:
            raise ForwardValidationError("No element-per-oxide factor is agreed")
        return oxide.scaled(self.element_per_oxide)

    def purity_breach(self, purity) -> str | None:
        if self.minimum_purity is None:
            return None
        value = _exact_decimal(purity, "purity")
        return None if value >= self.minimum_purity else f"purity {value} is below {self.minimum_purity}"
