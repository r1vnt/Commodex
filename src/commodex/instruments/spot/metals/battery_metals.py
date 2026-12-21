"""Lithium, nickel, cobalt and other active material concentrations."""

from dataclasses import dataclass

from ....core.units.assays.metals.battery_materials import BatteryMaterialAssay
from ...specifications.identifiers import _text
from .common import MetalSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class BatteryMetalSpot(MetalSpot):
    chemical_form: str
    assay: BatteryMaterialAssay

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        object.__setattr__(self, "chemical_form", _text(self.chemical_form, "chemical form"))
        if not isinstance(self.assay, BatteryMaterialAssay):
            raise TypeError("Expected a battery material assay")
