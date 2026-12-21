"""Coffee lots retain independent origin, grade, species and screen evidence."""

from dataclasses import dataclass

from ....core.units.assays.agriculture.softs import CoffeeQualitySpec
from ...specifications.identifiers import _text
from .common import AgriculturalSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class CoffeeSpot(AgriculturalSpot):
    species: str
    quality_types = (CoffeeQualitySpec,)

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "species", _text(self.species, "coffee species"))
