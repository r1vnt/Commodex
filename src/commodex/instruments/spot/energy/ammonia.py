"""Cargo or bulk supply with explicit emissions classification evidence."""

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text
from ..exceptions import MissingSpotInputError
from .cargo import CargoTerms
from .common import EnergySpot


class AmmoniaType(StrEnum):
    CONVENTIONAL = "conventional"
    LOW_EMISSIONS = "low_emissions"


@dataclass(frozen=True, slots=True, kw_only=True)
class AmmoniaSpot(EnergySpot):
    ammonia_type: AmmoniaType
    emissions_reference: str | None = None
    cargo: CargoTerms | None = None

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        object.__setattr__(self, "ammonia_type", AmmoniaType(self.ammonia_type))
        if self.ammonia_type == AmmoniaType.LOW_EMISSIONS and not self.emissions_reference:
            raise MissingSpotInputError("Supply the applicable low-emissions specification")
        if self.emissions_reference is not None:
            _text(self.emissions_reference, "emissions reference")
        if self.cargo is not None and not isinstance(self.cargo, CargoTerms):
            raise TypeError("Expected ammonia cargo particulars")
