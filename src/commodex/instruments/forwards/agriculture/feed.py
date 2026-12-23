"""Feed forwards: future bulk feed and feed ingredient purchases.

The nutritional and safety specification (protein, fibre, moisture,
mycotoxins...) is a set of quality limits; deliveries are checked against
them and a missing measurement is reported, never passed.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ...spot.agriculture.feed import FeedType
from ..commodity import is_mass
from ..exceptions import ForwardValidationError
from .common import AgriculturalForward

__all__ = ["FeedForward", "FeedType"]


@dataclass(frozen=True, slots=True, kw_only=True)
class FeedForward(AgriculturalForward):
    product: FeedType
    ingredient: str
    bulk: bool = True
    medicated: bool = False
    registration_reference: str | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "product", FeedType(self.product))
        object.__setattr__(self, "ingredient", _text(self.ingredient, "ingredient"))
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        if type(self.bulk) is not bool or type(self.medicated) is not bool:
            raise ForwardValidationError("State bulk and medicated explicitly")
        if self.medicated and not self.registration_reference:
            raise ForwardValidationError("Medicated feed names its registration")
        if not self.quality:
            raise ForwardValidationError("A feed forward states its specification limits")
