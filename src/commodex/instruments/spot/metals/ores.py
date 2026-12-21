"""Wet and dry ore quantities, grade and individual impurity assays."""

from dataclasses import dataclass

from ....core.units.assays.base import require_mass_basis
from ....core.units.assays.metals.ores import OreAssay
from ..contracts.commodity import CommoditySpot
from ..exceptions import SpotValidationError


@dataclass(frozen=True, slots=True, kw_only=True)
class OreSpot(CommoditySpot):
    assay: OreAssay

    def __post_init__(self):
        CommoditySpot.__post_init__(self)
        if not isinstance(self.assay, OreAssay):
            raise TypeError("Supply the applicable ore assay")

    def dry_weight(self, wet_mass):
        require_mass_basis(wet_mass, "wet")
        if wet_mass.magnitude < 0:
            raise SpotValidationError("Wet mass cannot be negative")
        return self.assay.wmt_to_dmt(wet_mass)

    def impurity_mass(self, wet_mass, *, element):
        return self.assay.dmt_to_impurity_mass(self.dry_weight(wet_mass), element)
