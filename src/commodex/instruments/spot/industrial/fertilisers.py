"""Nutrient quantities preserve the declared elemental or oxide basis."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.industrial.fertilisers import FertilizerAssay
from .common import IndustrialSpot


class FertiliserType(StrEnum):
    UREA = "urea"
    POTASH = "potash"
    PHOSPHATE = "phosphate"
    NPK = "npk"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class FertiliserSpot(IndustrialSpot):
    product: FertiliserType
    assay: FertilizerAssay | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        object.__setattr__(self, "product", FertiliserType(self.product))
        if self.assay is not None and not isinstance(self.assay, FertilizerAssay):
            raise TypeError("Expected a nutrient assay")

    def nutrient_mass(self, product_mass, *, nutrient):
        return self.require_assay().product_to_nutrient(product_mass, nutrient)
