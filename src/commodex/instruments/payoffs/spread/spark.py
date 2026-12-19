"""Spark spread payoff ``P_power - h * P_gas`` with explicit contractual heat rate or efficiency (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("SparkSpreadPayoff",)


def _resolve_heat_rate(heat_rate: Decimal | None, efficiency: Decimal | None) -> Decimal:
    if heat_rate is not None and efficiency is not None:
        raise ValueError("Specify either heat_rate or efficiency, not both")
    if heat_rate is not None:
        hr = _exact_decimal(heat_rate, "heat_rate")
        if hr <= Decimal("0"):
            raise ValueError(f"heat_rate must be > 0 (got {hr})")
        return hr
    if efficiency is not None:
        eff = _exact_decimal(efficiency, "efficiency")
        if eff <= Decimal("0") or eff > Decimal("1"):
            raise ValueError(f"efficiency must lie in (0, 1] (got {eff})")
        return Decimal("1") / eff
    raise ValueError("Spark/Dark spread requires an explicit contractual heat_rate or efficiency")


@dataclass(frozen=True, kw_only=True)
class SparkSpreadPayoff(BaseSpreadPayoff):
    """Electricity revenue minus gas input cost ``P_power - h * P_gas - C``."""

    power_price_key: str
    gas_price_key: str
    heat_rate: Decimal | None = None
    efficiency: Decimal | None = None
    power_normalisation: LegNormalisationSpec | None = None
    gas_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "power_price_key", _text(self.power_price_key, "power_price_key"))
        object.__setattr__(self, "gas_price_key", _text(self.gas_price_key, "gas_price_key"))
        _resolve_heat_rate(self.heat_rate, self.efficiency)
        super().__post_init__()

    @property
    def effective_heat_rate(self) -> Decimal:
        return _resolve_heat_rate(self.heat_rate, self.efficiency)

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
        )
