"""Physical hydrogen with externally measured purity and calorific basis."""

from dataclasses import dataclass

from ...observables.quality.types import QualityObservation
from .common import EnergySpot, HeatingValue


@dataclass(frozen=True, slots=True, kw_only=True)
class HydrogenSpot(EnergySpot):
    purity: QualityObservation | None = None
    heating_value: HeatingValue | None = None

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        if self.purity is not None and not isinstance(self.purity, QualityObservation):
            raise TypeError("Expected a purity observation")
        if self.heating_value is not None and not isinstance(self.heating_value, HeatingValue):
            raise TypeError("Expected a measured heating value")
