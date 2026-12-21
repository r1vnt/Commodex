"""Roundwood and finished timber with explicit recovery and moisture bases."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.agriculture.forestry import TimberAssay, TimberQualitySpec
from .common import IndustrialSpot


class ForestryProduct(StrEnum):
    TIMBER = "timber"
    LOGS = "logs"
    LUMBER = "lumber"
    WOOD_PRODUCT = "wood_product"


@dataclass(frozen=True, slots=True, kw_only=True)
class ForestrySpot(IndustrialSpot):
    product: ForestryProduct
    assay: TimberAssay | None = None
    quality: TimberQualitySpec | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        object.__setattr__(self, "product", ForestryProduct(self.product))
        if self.assay is not None and not isinstance(self.assay, TimberAssay):
            raise TypeError("Expected a timber assay")
        if self.quality is not None and not isinstance(self.quality, TimberQualitySpec):
            raise TypeError("Expected a timber quality specification")

    def sawn_volume(self, roundwood):
        return self.require_assay().sawn_volume(roundwood)
