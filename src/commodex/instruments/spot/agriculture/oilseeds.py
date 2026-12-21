"""Oilseed quality uses the supplied analytical moisture basis."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.agriculture.oilseeds import SoybeanQualitySpec
from ....core.units.assays.base import scale_mass
from ..exceptions import MissingSpotInputError, SpotValidationError
from .common import AgriculturalSpot, CropQuality


class Oilseed(StrEnum):
    SOYBEAN = "soybean"
    RAPESEED = "rapeseed"
    SUNFLOWER = "sunflower"


@dataclass(frozen=True, slots=True, kw_only=True)
class OilseedSpot(AgriculturalSpot):
    seed: Oilseed
    quality_types = (CropQuality, SoybeanQualitySpec)

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "seed", Oilseed(self.seed))
        if isinstance(self.quality, SoybeanQualitySpec) and self.seed != Oilseed.SOYBEAN:
            raise SpotValidationError("Soybean quality requires soybeans")

    def contained_oil(self, mass):
        if isinstance(self.quality, SoybeanQualitySpec):
            return self.quality.contained_oil_mass(mass, target_unit="kg")
        if self.quality is None or self.quality.oil_content_pct is None:
            raise MissingSpotInputError("Missing as-received oil percentage")
        return scale_mass(mass, self.quality.oil_content_pct / 100)
