"""Commodity terms bound to existing Spot contracts and supplied reference data."""

from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.delivery.imbalance import ImbalanceConvention, evaluate_delivery_imbalance
from ....core.units import Q_
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..contracts.commodity import CommoditySpot, references as references
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..quantities import CalorificBasis, energy_from_heating_value
from ..references import ObligationReference


def is_volume(unit):
    quantity = Q_(1, unit)
    return quantity.is_compatible_with("m^3") or (
        len(quantity.dimensionality) == 1 and any(
            key.startswith("[standard_gas_volume") and power == 1
            for key, power in quantity.dimensionality.items()
        )
    )


def unsigned(quantity):
    magnitude = _exact_decimal(quantity.magnitude, "physical quantity")
    if magnitude < 0:
        raise SpotValidationError("Unsigned physical quantities cannot be negative")
    return Q_(magnitude, quantity.units)


@dataclass(frozen=True, slots=True, kw_only=True)
class EnergySpot(CommoditySpot):
    """Commodity contract with energy-specific terms supplied by each family."""


@dataclass(frozen=True, slots=True, kw_only=True)
class HeatingValue:
    measurement_reference: str
    value: Decimal
    energy_unit: str
    per_unit: str
    basis: CalorificBasis

    def __post_init__(self):
        _text(self.measurement_reference, "heating value measurement")
        object.__setattr__(self, "value", _exact_decimal(self.value, "heating value"))
        object.__setattr__(self, "basis", CalorificBasis(self.basis))
        if self.value <= 0 or self.basis == CalorificBasis.NOT_APPLICABLE:
            raise SpotValidationError("A positive heating value and explicit basis are required")
        if not Q_(1, self.energy_unit).is_compatible_with("joule"):
            raise SpotValidationError("Expected an energy numerator")
        if not (is_volume(self.per_unit) or Q_(1, self.per_unit).is_compatible_with("kg")):
            raise SpotValidationError("Heating value requires a volume or mass denominator")

    def payable_energy(self, measurement, *, target_unit):
        result = energy_from_heating_value(
            measurement, heating_value=self.value, energy_unit=self.energy_unit, per_unit=self.per_unit,
            calorific_basis=self.basis, target_unit=target_unit,
        )
        return replace(result, metadata={**result.metadata, "heating_value_reference": self.measurement_reference})


class BalanceKind(StrEnum):
    BALANCING = "balancing"
    IMBALANCE = "imbalance"


@dataclass(frozen=True, slots=True, kw_only=True)
class BalanceObligation:
    reference: ObligationReference
    kind: BalanceKind
    convention: ImbalanceConvention
    unit: str

    def __post_init__(self):
        object.__setattr__(self, "kind", BalanceKind(self.kind))
        if not isinstance(self.reference, ObligationReference) or not isinstance(self.convention, ImbalanceConvention):
            raise SpotValidationError("Supply an obligation reference and contractual imbalance convention")
        Q_(1, self.unit)

    def evaluate(self, *, scheduled, delivered):
        """Compare Core quantities independently of spot price determination."""
        if scheduled is None or delivered is None:
            raise MissingSpotInputError("Both scheduled and delivered quantities are required")
        return evaluate_delivery_imbalance(
            self.convention, scheduled_quantity=unsigned(scheduled).to(self.unit).magnitude,
            delivered_quantity=unsigned(delivered).to(self.unit).magnitude,
        )
