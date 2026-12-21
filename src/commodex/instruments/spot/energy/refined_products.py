"""Grade and seasonal requirements are supplied by the parties."""

from dataclasses import dataclass
from enum import StrEnum

from ...observables.quality.types import QualityObservation
from ...specifications.identifiers import _text
from .common import EnergySpot


class RefinedProduct(StrEnum):
    GASOLINE = "gasoline"
    BLENDING_COMPONENT = "blending_component"
    DIESEL = "diesel"
    GASOIL = "gasoil"
    JET_FUEL = "jet_fuel"
    KEROSENE = "kerosene"
    FUEL_OIL = "fuel_oil"
    MARINE_FUEL = "marine_fuel"
    NAPHTHA = "naphtha"
    PETROLEUM_COKE = "petroleum_coke"
    BITUMEN = "bitumen"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class RefinedProductSpot(EnergySpot):
    product: RefinedProduct
    sulphur: QualityObservation | None = None
    density: QualityObservation | None = None
    seasonal_specification: str | None = None

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        object.__setattr__(self, "product", RefinedProduct(self.product))
        for record in (self.sulphur, self.density):
            if record is not None and not isinstance(record, QualityObservation):
                raise TypeError("Expected a unit-aware quality observation")
        if self.seasonal_specification is not None:
            _text(self.seasonal_specification, "seasonal specification")
