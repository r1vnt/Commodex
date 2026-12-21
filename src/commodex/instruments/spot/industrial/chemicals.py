"""Industrial chemical purchases with explicit solution concentration."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.industrial.chemicals import ChemicalSolutionAssay
from .common import IndustrialSpot


class ChemicalType(StrEnum):
    METHANOL = "methanol"
    SOLVENT = "solvent"
    ACID = "acid"
    ALKALI = "alkali"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class ChemicalSpot(IndustrialSpot):
    product: ChemicalType
    assay: ChemicalSolutionAssay | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        object.__setattr__(self, "product", ChemicalType(self.product))
        if self.assay is not None and not isinstance(self.assay, ChemicalSolutionAssay):
            raise TypeError("Expected a chemical solution assay")

    def active_mass(self, solution_mass):
        return self.require_assay().active_mass(solution_mass)
