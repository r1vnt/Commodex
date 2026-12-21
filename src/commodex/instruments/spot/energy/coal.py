"""Thermal and metallurgical coal with explicit moisture and energy bases."""

from dataclasses import dataclass
from enum import StrEnum

from ..quantities.adjustments import moisture_adjusted_weight
from .common import EnergySpot, HeatingValue


class CoalType(StrEnum):
    THERMAL = "thermal"
    METALLURGICAL = "metallurgical"


@dataclass(frozen=True, slots=True, kw_only=True)
class CoalSpot(EnergySpot):
    coal_type: CoalType
    heating_value: HeatingValue | None = None

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        object.__setattr__(self, "coal_type", CoalType(self.coal_type))
        if self.heating_value is not None and not isinstance(self.heating_value, HeatingValue):
            raise TypeError("Expected a measured heating value")

    adjusted_mass = staticmethod(moisture_adjusted_weight)
