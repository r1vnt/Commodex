"""Clean spark spread ``CSS = P_power - h * P_gas - e * P_carbon`` (Section 13.5)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec
from .spark import _resolve_heat_rate

__all__ = ("CleanSparkSpreadPayoff",)


def _resolve_emissions_intensity(
    *,
    heat_rate: Decimal,
    thermal_emissions_factor: Decimal | None,
    electric_emissions_factor: Decimal | None,
) -> Decimal:
    if thermal_emissions_factor is not None and electric_emissions_factor is not None:
        raise ValueError("Specify either thermal_emissions_factor or electric_emissions_factor, not both")
    if electric_emissions_factor is not None:
        ef = _exact_decimal(electric_emissions_factor, "electric_emissions_factor")
        if ef < Decimal("0"):
            raise ValueError("electric_emissions_factor must be >= 0")
        return ef
    if thermal_emissions_factor is not None:
        tf = _exact_decimal(thermal_emissions_factor, "thermal_emissions_factor")
        if tf < Decimal("0"):
            raise ValueError("thermal_emissions_factor must be >= 0")
        # tCO2 / MWh_electric = (tCO2 / MWh_thermal) * (MWh_thermal / MWh_electric)
        return tf * heat_rate
    raise ValueError("Clean spread requires an explicit contractual thermal_emissions_factor or electric_emissions_factor")


@dataclass(frozen=True, kw_only=True)
class CleanSparkSpreadPayoff(BaseSpreadPayoff):
    """Clean spark spread ``CSS = P_power - h * P_gas - e * P_carbon - C`` (Section 13.5).

    All efficiencies, heat rates, and emissions factors must be supplied explicitly by contract terms.
    """

    power_price_key: str
    gas_price_key: str
    carbon_price_key: str
    heat_rate: Decimal | None = None
    efficiency: Decimal | None = None
    thermal_emissions_factor: Decimal | None = None   # e.g. 0.20 tCO2 / MWh_thermal
    electric_emissions_factor: Decimal | None = None  # direct tCO2 / MWh_electric
    power_normalisation: LegNormalisationSpec | None = None
    gas_normalisation: LegNormalisationSpec | None = None
    carbon_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "power_price_key", _text(self.power_price_key, "power_price_key"))
        object.__setattr__(self, "gas_price_key", _text(self.gas_price_key, "gas_price_key"))
        object.__setattr__(self, "carbon_price_key", _text(self.carbon_price_key, "carbon_price_key"))
        hr = _resolve_heat_rate(self.heat_rate, self.efficiency)
        _resolve_emissions_intensity(
            heat_rate=hr,
            thermal_emissions_factor=self.thermal_emissions_factor,
            electric_emissions_factor=self.electric_emissions_factor,
        )
        super().__post_init__()

    @property
    def effective_heat_rate(self) -> Decimal:
        return _resolve_heat_rate(self.heat_rate, self.efficiency)

    @property
    def effective_emissions_factor(self) -> Decimal:
        return _resolve_emissions_intensity(
            heat_rate=self.effective_heat_rate,
            thermal_emissions_factor=self.thermal_emissions_factor,
            electric_emissions_factor=self.electric_emissions_factor,
        )

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(
                leg_id="power_revenue",
                price_key=self.power_price_key,
                coefficient=Decimal("1"),
                normalisation=self.power_normalisation,
                role="output",
            ),
            SpreadLegSpec(
                leg_id="fuel_input_cost",
                price_key=self.gas_price_key,
                coefficient=-self.effective_heat_rate,
                normalisation=self.gas_normalisation,
                role="input",
            ),
            SpreadLegSpec(
                leg_id="emissions_cost",
                price_key=self.carbon_price_key,
                coefficient=-self.effective_emissions_factor,
                normalisation=self.carbon_normalisation,
                role="emissions",
            ),
        )
