"""Scrap grading and recoverable content from supplied multi-element assays."""

from dataclasses import dataclass

from ....core.units.assays.metals.scrap import MetalScrapAssay
from ..contracts.commodity import references
from .common import MetalSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class ScrapSpot(MetalSpot):
    ferrous: bool
    assay: MetalScrapAssay
    contamination_references: tuple[str, ...] = ()

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        if type(self.ferrous) is not bool or not isinstance(self.assay, MetalScrapAssay):
            raise TypeError("Supply scrap classification and assay")
        object.__setattr__(self, "contamination_references", references(self.contamination_references, "contamination"))

    def recovered_mass(self, quantity, *, component, mass_basis):
        return self.assay.recovered_mass(quantity, component=component, mass_basis=mass_basis)
