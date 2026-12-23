"""Sugar forwards: future production, polarisation and raw or refined grades.

Raw sugar is priced on a base polarisation (commonly 96 degrees) with a
contractual scale: each degree above the base adds ``premium_per_degree`` of
the price, each degree below removes ``discount_per_degree``, within the
agreed minimum and maximum. Refined sugar is checked against a colour
(ICUMSA) maximum instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...spot.agriculture.sugar import SugarType
from ..commodity import is_mass, positive
from ..exceptions import ForwardValidationError
from .common import AgriculturalForward

__all__ = ["PolarisationScale", "SugarForward", "SugarType"]


@dataclass(frozen=True, slots=True, kw_only=True)
class PolarisationScale:
    base: Decimal
    premium_per_degree: Decimal
    discount_per_degree: Decimal
    minimum: Decimal
    maximum: Decimal

    def __post_init__(self):
        for name in ("base", "minimum", "maximum"):
            object.__setattr__(self, name, positive(getattr(self, name), name))
        for name in ("premium_per_degree", "discount_per_degree"):
            object.__setattr__(self, name, positive(getattr(self, name), name))
        if not self.minimum <= self.base <= self.maximum:
            raise ForwardValidationError("The base polarisation lies between the minimum and maximum")

    def adjustment(self, price, polarisation) -> Decimal:
        """Signed per-unit adjustment; ``*_per_degree`` are fractions of the price."""
        pol = _exact_decimal(polarisation, "polarisation")
        if pol < self.minimum:
            raise ForwardValidationError(f"Polarisation {pol} is below the contractual minimum")
        pol = min(pol, self.maximum)
        rate = self.premium_per_degree if pol >= self.base else self.discount_per_degree
        return _exact_decimal(price, "price") * (pol - self.base) * rate


@dataclass(frozen=True, slots=True, kw_only=True)
class SugarForward(AgriculturalForward):
    product: SugarType
    polarisation: PolarisationScale | None = None
    maximum_icumsa: Decimal | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "product", SugarType(self.product))
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        if self.polarisation is not None:
            if not isinstance(self.polarisation, PolarisationScale):
                raise ForwardValidationError("Expected a polarisation scale")
            if self.product is not SugarType.RAW:
                raise ForwardValidationError("A polarisation scale applies to raw sugar")
        if self.maximum_icumsa is not None:
            if self.product is not SugarType.REFINED:
                raise ForwardValidationError("An ICUMSA colour limit applies to refined sugar")
            object.__setattr__(self, "maximum_icumsa", positive(self.maximum_icumsa, "ICUMSA maximum"))

    def polarisation_adjustment(self, price, polarisation) -> Decimal:
        if self.polarisation is None:
            raise ForwardValidationError("No polarisation scale is agreed")
        return self.polarisation.adjustment(price, polarisation)

    def colour_breach(self, icumsa) -> str | None:
        if self.maximum_icumsa is None:
            raise ForwardValidationError("No ICUMSA limit is agreed")
        value = _exact_decimal(icumsa, "ICUMSA")
        return None if value <= self.maximum_icumsa else f"ICUMSA {value} exceeds {self.maximum_icumsa}"
