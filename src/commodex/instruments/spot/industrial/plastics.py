"""Polymer grades and explicitly specified processing yields."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.industrial.polymers import PolymerAssay, RecycledPolymerAssay
from ..exceptions import SpotValidationError
from .common import IndustrialSpot


class Polymer(StrEnum):
    PE = "PE"
    HDPE = "HDPE"
    LDPE = "LDPE"
    LLDPE = "LLDPE"
    PP = "PP"
    PVC = "PVC"
    PET = "PET"
    PS = "PS"
    ABS = "ABS"


@dataclass(frozen=True, slots=True, kw_only=True)
class PlasticSpot(IndustrialSpot):
    polymer: Polymer
    assay: PolymerAssay | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        object.__setattr__(self, "polymer", Polymer(self.polymer))
        if isinstance(self.assay, RecycledPolymerAssay):
            raise SpotValidationError("Use recycled material terms for a staged recovery assay")
        if self.assay is not None and (not isinstance(self.assay, PolymerAssay) or self.assay.polymer != self.polymer):
            raise SpotValidationError("Polymer and assay differ")

    def pellet_mass(self, mass, *, process_yield_fraction):
        return self.require_assay().pellet_mass(mass, process_yield_fraction=process_yield_fraction)
