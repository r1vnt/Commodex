"""LNG cargoes with an explicitly selected handover and calorific measurement."""

from dataclasses import dataclass

from ..exceptions import SpotValidationError
from .cargo import CargoMeasurements, CargoTerms
from .common import EnergySpot, HeatingValue


@dataclass(frozen=True, slots=True, kw_only=True)
class LNGSpot(EnergySpot):
    cargo: CargoTerms

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        if not isinstance(self.cargo, CargoTerms):
            raise SpotValidationError("Expected LNG cargo particulars")
        self.require_price_basis("MJ")

    def payable_energy(self, records: CargoMeasurements, *, stage, heating_value: HeatingValue, target_unit):
        return heating_value.payable_energy(records.select(self.cargo, stage), target_unit=target_unit)
