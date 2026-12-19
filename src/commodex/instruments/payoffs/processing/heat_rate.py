"""Heat-rate and thermal-efficiency conversion conventions for power generation (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal

__all__ = ("HeatRateSpec",)


@dataclass(frozen=True, slots=True, kw_only=True)
class HeatRateSpec:
    """Contractual plant heat rate ``HR`` (fuel energy per electric output) or efficiency ``eta = 1 / HR``."""

    heat_rate: Decimal | None = None  # e.g. 2.0 MWh_th / MWh_e or 7.0 MMBtu / MWh
    thermal_efficiency: Decimal | None = None  # e.g. 0.50 (50% efficiency => HR = 2.0)
    fuel_unit: str = "MWh"
    power_unit: str = "MWh"

    def __post_init__(self) -> None:
        if self.heat_rate is None and self.thermal_efficiency is None:
            raise ValueError("HeatRateSpec requires either heat_rate or thermal_efficiency")
        if self.heat_rate is not None and self.thermal_efficiency is not None:
            raise ValueError("Specify either heat_rate or thermal_efficiency, not both")
        if self.heat_rate is not None:
            hr = _exact_decimal(self.heat_rate, "heat_rate")
            if hr <= Decimal("0"):
                raise ValueError("heat_rate must be > 0")
            object.__setattr__(self, "heat_rate", hr)
        if self.thermal_efficiency is not None:
            eff = _exact_decimal(self.thermal_efficiency, "thermal_efficiency")
            if eff <= Decimal("0") or eff > Decimal("1"):
                raise ValueError("thermal_efficiency must lie in (0, 1]")
            object.__setattr__(self, "thermal_efficiency", eff)
        object.__setattr__(self, "fuel_unit", _text(self.fuel_unit, "fuel_unit"))
        object.__setattr__(self, "power_unit", _text(self.power_unit, "power_unit"))

    @property
    def effective_heat_rate(self) -> Decimal:
        if self.heat_rate is not None:
            return self.heat_rate
        assert self.thermal_efficiency is not None
        return Decimal("1") / self.thermal_efficiency

    def fuel_required(self, power_output: Decimal) -> Decimal:
        return _exact_decimal(power_output, "power_output") * self.effective_heat_rate
