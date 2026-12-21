"""Feed grains, meals, forage and ingredients with supplied nutrient assays."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.agriculture.feedstocks import AnimalFeedAssay
from ..exceptions import MissingSpotInputError
from .common import AgriculturalSpot


class FeedType(StrEnum):
    GRAIN = "grain"
    MEAL = "meal"
    FORAGE = "forage"
    INGREDIENT = "ingredient"


@dataclass(frozen=True, slots=True, kw_only=True)
class FeedSpot(AgriculturalSpot):
    product: FeedType
    assay: AnimalFeedAssay | None = None

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "product", FeedType(self.product))
        if self.assay is not None and not isinstance(self.assay, AnimalFeedAssay):
            raise TypeError("Expected a feed assay")

    def nutrient_mass(self, mass, *, nutrient, mass_basis):
        if self.assay is None:
            raise MissingSpotInputError("Missing feed assay")
        return self.assay.nutrient_mass(mass, nutrient=nutrient, mass_basis=mass_basis)
