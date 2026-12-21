"""Sugar purchase terms with explicit contractual reference polarisation."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units.assays.agriculture.softs import SugarQualitySpec
from ..exceptions import MissingSpotInputError
from .common import AgriculturalSpot


class SugarType(StrEnum):
    RAW = "raw"
    REFINED = "refined"


@dataclass(frozen=True, slots=True, kw_only=True)
class SugarSpot(AgriculturalSpot):
    product: SugarType
    quality_types = (SugarQualitySpec,)

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "product", SugarType(self.product))

    def equivalent_weight(self, mass, *, reference_pol_deg_z, target_unit):
        if self.quality is None:
            raise MissingSpotInputError("Measured polarisation is required")
        return self.quality.normalize_to_reference_pol(
            mass, reference_pol_deg_z=reference_pol_deg_z, target_unit=target_unit,
        )
