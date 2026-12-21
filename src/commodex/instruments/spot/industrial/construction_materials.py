"""Bulk construction materials with product-specific conversion specifications."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.industrial.construction_materials import (
    AggregateAssay, CementClinkerAssay, RefractoryMaterialAssay,
)
from ..exceptions import SpotValidationError
from .common import IndustrialSpot


class ConstructionMaterial(StrEnum):
    CEMENT = "cement"
    CLINKER = "clinker"
    AGGREGATE = "aggregate"
    REFRACTORY = "refractory"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConstructionMaterialSpot(IndustrialSpot):
    product: ConstructionMaterial
    assay: AggregateAssay | CementClinkerAssay | RefractoryMaterialAssay | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        object.__setattr__(self, "product", ConstructionMaterial(self.product))
        expected = {
            ConstructionMaterial.CEMENT: CementClinkerAssay, ConstructionMaterial.CLINKER: CementClinkerAssay,
            ConstructionMaterial.AGGREGATE: AggregateAssay, ConstructionMaterial.REFRACTORY: RefractoryMaterialAssay,
        }
        if self.assay is not None and not isinstance(self.assay, expected.get(self.product, ())):
            raise SpotValidationError("Incompatible construction material assay")
