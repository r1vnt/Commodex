"""Material transfers with specialised specifications supplied by reference."""

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..references import SpecificationReference
from .common import EnergySpot


@dataclass(frozen=True, slots=True, kw_only=True)
class NuclearFuelSpot(EnergySpot):
    material: str
    material_specification: SpecificationReference

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        object.__setattr__(self, "material", _text(self.material, "fuel material"))
        if not isinstance(self.material_specification, SpecificationReference):
            raise TypeError("Expected a specialised material specification reference")
