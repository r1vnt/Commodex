"""Mass-based LPG consideration at the contractually selected handover."""

from dataclasses import dataclass

from ....core.units import Q_
from ..exceptions import SpotValidationError
from ..quantities import PayableQuantityRule
from .cargo import CargoMeasurements, CargoTerms
from .common import EnergySpot


@dataclass(frozen=True, slots=True, kw_only=True)
class LPGSpot(EnergySpot):
    cargo: CargoTerms

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        if not isinstance(self.cargo, CargoTerms):
            raise SpotValidationError("Expected LPG cargo particulars")
        self.require_price_basis("kg")

    def payable_mass(self, records: CargoMeasurements, *, rule: PayableQuantityRule):
        if not Q_(1, rule.unit).is_compatible_with("kg"):
            raise SpotValidationError("LPG payable quantity must be mass")
        return rule.apply(records.select(self.cargo, rule.source_stage))
