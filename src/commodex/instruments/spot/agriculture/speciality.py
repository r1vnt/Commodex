"""Named speciality products with externally supplied lot and quality requirements."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.agriculture.fruit import FruitConcentrateAssay
from ....core.units.assays.agriculture.specialty import SpiceAssay, TeaAssay
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError
from .common import AgriculturalSpot


class SpecialityType(StrEnum):
    SPICE = "spice"
    TEA = "tea"
    FRUIT = "fruit"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class SpecialitySpot(AgriculturalSpot):
    product: SpecialityType
    name: str
    assay: SpiceAssay | TeaAssay | FruitConcentrateAssay | None = None

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "product", SpecialityType(self.product))
        object.__setattr__(self, "name", _text(self.name, "product name"))
        expected = {SpecialityType.SPICE: SpiceAssay, SpecialityType.TEA: TeaAssay,
                    SpecialityType.FRUIT: FruitConcentrateAssay}
        if self.assay is not None and not isinstance(self.assay, expected.get(self.product, ())):
            raise SpotValidationError("Incompatible speciality assay")
