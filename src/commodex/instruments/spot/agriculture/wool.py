"""Greasy weight and derived clean weight remain separate."""

from dataclasses import dataclass

from ....core.units.assays.agriculture.fibres import WoolQualitySpec
from ..exceptions import MissingSpotInputError
from ..quantities import QuantityObservation
from .common import AgriculturalSpot, check_weight


@dataclass(frozen=True, slots=True, kw_only=True)
class WoolSpot(AgriculturalSpot):
    greasy_weight: QuantityObservation | None = None
    quality_types = (WoolQualitySpec,)

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        check_weight(self.greasy_weight)

    def clean_weight(self, *, target_unit):
        if self.greasy_weight is None or self.quality is None:
            raise MissingSpotInputError("Supply greasy weight and wool yield")
        return self.quality.greasy_to_clean_mass(self.greasy_weight.quantity, target_unit=target_unit)
