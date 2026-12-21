"""Gas mass and volume on an explicitly supplied reference state and backend."""

from dataclasses import dataclass
from enum import StrEnum

from ....core.units import Q_
from ....core.units.assays.industrial.industrial_gases import IndustrialGasAssay
from ..exceptions import SpotValidationError
from .common import IndustrialSpot


class IndustrialGas(StrEnum):
    OXYGEN = "oxygen"
    NITROGEN = "nitrogen"
    HELIUM = "helium"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class IndustrialGasSpot(IndustrialSpot):
    gas: IndustrialGas
    assay: IndustrialGasAssay | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        object.__setattr__(self, "gas", IndustrialGas(self.gas))
        if self.assay is not None:
            if not isinstance(self.assay, IndustrialGasAssay):
                raise TypeError("Expected an industrial gas assay")
            component = {IndustrialGas.NITROGEN: "N2", IndustrialGas.OXYGEN: "O2", IndustrialGas.HELIUM: "He"}.get(self.gas)
            if component and not self.assay.gas_composition.mole_fractions.get(component):
                raise SpotValidationError("Contracted gas absent from assay")
            conditions = self.terms.conditions
            ref = self.assay.reference
            if conditions and (
                conditions.core_conditions not in (None, ref)
                or conditions.compressibility_factor not in (None, ref.compressibility_factor)
                or conditions.standard_id not in (None, ref.standard_id)
                or (conditions.temperature is not None
                    and Q_(conditions.temperature, conditions.temperature_unit) != ref.temperature)
                or (conditions.pressure is not None
                    and Q_(conditions.pressure, conditions.pressure_unit) != ref.absolute_pressure)
            ):
                raise SpotValidationError("Conflicting gas reference conditions")

    def mass_at_reference_conditions(self, gas_volume):
        return self.require_assay().gas_volume_to_mass(gas_volume)
