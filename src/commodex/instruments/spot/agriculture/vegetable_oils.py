"""Bulk oil purchases with optional density and temperature conventions."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.agriculture.vegetable_oils import VegetableOilAssay, VegetableOilQualitySpec
from ..exceptions import MissingSpotInputError, SpotValidationError
from .common import AgriculturalSpot, reference_volume


class VegetableOil(StrEnum):
    PALM = "palm"
    SOYBEAN = "soybean"
    SUNFLOWER = "sunflower"
    RAPESEED = "rapeseed"


@dataclass(frozen=True, slots=True, kw_only=True)
class VegetableOilSpot(AgriculturalSpot):
    oil: VegetableOil
    assay: VegetableOilAssay | None = None
    quality_types = (VegetableOilQualitySpec,)

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "oil", VegetableOil(self.oil))
        if self.assay is not None and (not isinstance(self.assay, VegetableOilAssay) or self.assay.commodity != self.oil):
            raise SpotValidationError("Oil and density assay differ")

    def mass_at_reference_conditions(self, volume):
        if self.assay is None or self.assay.density is None:
            raise MissingSpotInputError("Supply density at the applicable reference conditions")
        return self.assay.volume_to_mass(reference_volume(volume))
