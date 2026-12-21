"""Preserve the contractual oxide or elemental reporting basis."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.units.assays.metals.rare_earths import RareEarthAssay
from .common import MetalSpot, fraction


class RareEarthBasis(StrEnum):
    ELEMENT = "element"
    OXIDE = "oxide"
    TOTAL_OXIDES = "total_oxides"


@dataclass(frozen=True, slots=True, kw_only=True)
class RareEarthSpot(MetalSpot):
    basis: RareEarthBasis
    assay: RareEarthAssay
    purity_fraction: Decimal

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        object.__setattr__(self, "basis", RareEarthBasis(self.basis))
        object.__setattr__(self, "purity_fraction", fraction(self.purity_fraction, "purity"))
        if not isinstance(self.assay, RareEarthAssay):
            raise TypeError("Expected an oxide composition assay")

    def contained_mass(self, quantity, *, mass_basis, component=None):
        if self.basis == RareEarthBasis.TOTAL_OXIDES:
            if component is not None:
                raise ValueError("Total oxides include all reported components")
            return self.assay.treo_mass(quantity, mass_basis=mass_basis)
        if self.basis == RareEarthBasis.OXIDE:
            return self.assay.oxide_mass(quantity, oxide=component, mass_basis=mass_basis)
        return self.assay.element_mass(quantity, element=component, mass_basis=mass_basis)
