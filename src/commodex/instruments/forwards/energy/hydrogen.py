"""Hydrogen forwards: future deliveries with a purity minimum and a stated energy basis.

The energy content is a measured :class:`HeatingValue` on an explicit lower
or higher heating-value basis, so a price per energy unit and a price per
kilogram stay convertible without assuming which basis applies. Delivery may
be by pipeline, as compressed gas, as liquid, or in a named carrier.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import (
    EnergyForward,
    HeatingValue,
    QualityLimit,
    energy_of,
    is_energy,
    is_mass,
)

__all__ = ["HydrogenDeliveryForm", "HydrogenForward"]


class HydrogenDeliveryForm(StrEnum):
    PIPELINE = "pipeline"
    COMPRESSED_GAS = "compressed_gas"
    LIQUID = "liquid"
    CARRIER = "carrier"


@dataclass(frozen=True, slots=True, kw_only=True)
class HydrogenForward(EnergyForward):
    form: HydrogenDeliveryForm
    minimum_purity: Decimal
    purity_unit: str = "mol%"
    heating_value: HeatingValue | None = None
    carrier_reference: str | None = None
    certification_reference: str | None = None

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "form", HydrogenDeliveryForm(self.form))
        purity = _exact_decimal(self.minimum_purity, "minimum purity")
        if not 0 < purity <= 100:
            raise ForwardValidationError("Minimum purity is a percentage up to 100")
        object.__setattr__(self, "minimum_purity", purity)
        if (self.form is HydrogenDeliveryForm.CARRIER) != bool(self.carrier_reference):
            raise ForwardValidationError("Carrier delivery (and only it) names the carrier")
        for name in ("carrier_reference", "certification_reference"):
            if getattr(self, name) is not None:
                _text(getattr(self, name), name)
        if self.heating_value is not None and not isinstance(self.heating_value, HeatingValue):
            raise ForwardValidationError("Expected a measured heating value")
        self.require_price_basis("kg", "MJ")
        self.require_quantity_unit(lambda u: is_mass(u) or is_energy(u), "a mass or energy")
        if is_energy(self.quantity_unit) and self.heating_value is None and self.physical:
            raise ForwardValidationError("An energy quantity of physical hydrogen needs its heating-value basis")

    @property
    def purity_limit(self) -> QualityLimit:
        return QualityLimit(attribute_id="purity", unit=self.purity_unit, minimum=self.minimum_purity)

    def purity_breach(self, measured) -> str | None:
        return self.purity_limit.breach(measured)

    def energy_of(self, mass: QuantityAmount, *, target_unit: str = "MWh") -> QuantityAmount:
        if self.heating_value is None:
            raise ForwardValidationError("No heating-value basis agreed")
        return energy_of(mass, self.heating_value, target_unit=target_unit)
