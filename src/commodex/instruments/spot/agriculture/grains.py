"""Bulk grain contracts with explicit bushel, test weight and moisture bases."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.agriculture.grains import BarleyQualitySpec, CornQualitySpec, GrainAssay, WheatQualitySpec
from ....core.units.assays.agriculture.rice import RiceQualitySpec
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..quantities import grain_weight
from .common import AgriculturalSpot, CropQuality


class Grain(StrEnum):
    WHEAT = "wheat"
    CORN = "corn"
    BARLEY = "barley"
    RICE = "rice"
    OATS = "oats"
    SORGHUM = "sorghum"


_GRAIN_QUALITY = {
    Grain.WHEAT: WheatQualitySpec, Grain.CORN: CornQualitySpec,
    Grain.BARLEY: BarleyQualitySpec, Grain.RICE: RiceQualitySpec,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class GrainSpot(AgriculturalSpot):
    grain: Grain
    assay: GrainAssay | None = None
    quality_types = (CropQuality, *_GRAIN_QUALITY.values())

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "grain", Grain(self.grain))
        expected = _GRAIN_QUALITY.get(self.grain, CropQuality)
        if self.quality is not None and not isinstance(self.quality, (CropQuality, expected)):
            raise SpotValidationError("Quality evidence belongs to a different grain")
        if self.assay is not None and (not isinstance(self.assay, GrainAssay) or self.assay.grain != self.grain):
            raise SpotValidationError("Grain and conversion assay differ")

    def bushels(self, mass):
        if self.assay is None:
            raise MissingSpotInputError("A contractual bushel weight is required")
        return self.assay.mass_to_bushels(mass)

    def adjusted_weight(self, record, *, base_moisture_pct, allow_moisture_gain, target_unit):
        actual = getattr(self.quality, "moisture_pct", None)
        if actual is None:
            raise MissingSpotInputError("Missing grain moisture")
        return grain_weight(record, actual_moisture_pct=actual, base_moisture_pct=base_moisture_pct,
                            allow_moisture_gain=allow_moisture_gain, target_unit=target_unit)
