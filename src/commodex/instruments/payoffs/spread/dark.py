"""Dark spread payoff ``P_power - h * P_coal`` with explicit contractual heat rate/efficiency (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec
from .spark import _resolve_heat_rate

__all__ = ("DarkSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class DarkSpreadPayoff(BaseSpreadPayoff):
    """Electricity revenue minus coal input cost ``P_power - (h / coal_mwh_per_tonne) * P_coal - C``."""

    power_price_key: str
    coal_price_key: str
    heat_rate: Decimal | None = None
    efficiency: Decimal | None = None
    coal_mwh_thermal_per_unit: Decimal = Decimal("1")
    power_normalisation: LegNormalisationSpec | None = None
    coal_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "power_price_key", _text(self.power_price_key, "power_price_key"))
        object.__setattr__(self, "coal_price_key", _text(self.coal_price_key, "coal_price_key"))
        _resolve_heat_rate(self.heat_rate, self.efficiency)
        conv = _exact_decimal(self.coal_mwh_thermal_per_unit, "coal_mwh_thermal_per_unit")
        if conv <= Decimal("0"):
            raise ValueError(f"coal_mwh_thermal_per_unit must be > 0 (got {conv})")
        object.__setattr__(self, "coal_mwh_thermal_per_unit", conv)
        super().__post_init__()

    @property
    def effective_heat_rate(self) -> Decimal:
        return _resolve_heat_rate(self.heat_rate, self.efficiency)

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        coal_coeff = self.effective_heat_rate / self.coal_mwh_thermal_per_unit
        return (
            SpreadLegSpec(
                leg_id="power_revenue",
                price_key=self.power_price_key,
                coefficient=Decimal("1"),
                normalisation=self.power_normalisation,
                role="output",
            ),
            SpreadLegSpec(
                leg_id="coal_input_cost",
                price_key=self.coal_price_key,
                coefficient=-coal_coeff,
                normalisation=self.coal_normalisation,
                role="input",
            ),
        )
