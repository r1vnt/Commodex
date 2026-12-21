"""Warehouse and location terms for externally graded base metals."""

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError
from ..references import LocationReference
from .common import MetalSpot


class BaseMetal(StrEnum):
    COPPER = "copper"
    ALUMINIUM = "aluminium"
    ZINC = "zinc"
    NICKEL = "nickel"
    LEAD = "lead"
    TIN = "tin"


@dataclass(frozen=True, slots=True, kw_only=True)
class BaseMetalSpot(MetalSpot):
    metal: BaseMetal
    shape: str
    warehouse: LocationReference | None = None

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        object.__setattr__(self, "metal", BaseMetal(self.metal))
        object.__setattr__(self, "shape", _text(self.shape, "shape"))
        if self.warehouse is not None and not isinstance(self.warehouse, LocationReference):
            raise TypeError("Expected a warehouse reference")

    def delivery_obligation(self, *, locations, **terms):
        if self.warehouse and (locations.facility or locations.commercial).location_id != self.warehouse.location_id:
            raise SpotValidationError("Incorrect warehouse for this contract")
        return MetalSpot.delivery_obligation(self, locations=locations, **terms)
