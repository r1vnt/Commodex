"""Shared base and explicit time-basis rate conventions for capacity payoffs (Section 22.1).

Strictly distinguishes capacity-rate time bases (e.g. ``EUR/MW/month`` vs ``EUR/MW/day`` vs ``EUR/MWh``)
so incompatible rate and billing bases cannot be silently conflated.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import RoundingConfig, _normalize_ccy, resolve_linear_input, validate_contract_multiplier
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide

__all__ = (
    "CapacityRateTimeBasis",
    "CapacityRateSpec",
    "BaseCapacityPayoff",
)


class CapacityRateTimeBasis(StrEnum):
    """Explicit temporal basis of a capacity tariff (e.g. EUR/MW/month is NOT EUR/MWh)."""

    PER_HOUR = "per_hour"  # e.g. EUR/MW/h (equivalent to EUR/MWh over 1 hour)
    PER_DAY = "per_day"  # e.g. EUR/MW/day or USD/(MMBtu/d)/day
    PER_MONTH = "per_month"  # e.g. EUR/MW/month
    PER_QUARTER = "per_quarter"
    PER_YEAR = "per_year"  # e.g. EUR/MW/year
    PER_CONTRACT_PERIOD = "per_contract_period"  # Flat per contractual delivery period
    PER_ENERGY_UNIT = "per_energy_unit"  # Variable utilisation rate (e.g. EUR/MWh)


@dataclass(frozen=True, slots=True, kw_only=True)
class CapacityRateSpec:
    """Explicit capacity rate binding numeric tariff, capacity unit, currency, and time basis."""

    rate: Decimal | None = None
    rate_key: str | None = None
    capacity_unit: str
    time_basis: CapacityRateTimeBasis
    currency: str

    def __post_init__(self) -> None:
        if self.rate is not None:
            r = _exact_decimal(self.rate, "rate")
            if r < Decimal("0"):
                raise ValueError(f"Capacity rate must be >= 0 (got {r})")
            object.__setattr__(self, "rate", r)
        if self.rate_key is not None:
            object.__setattr__(self, "rate_key", _text(self.rate_key, "rate_key"))
        if self.rate is None and self.rate_key is None:
            raise ValueError("CapacityRateSpec requires either rate or rate_key")
        cu = _text(self.capacity_unit, "capacity_unit")
        validate_unit_string(cu)
        object.__setattr__(self, "capacity_unit", cu)
        tb = (
            self.time_basis
            if isinstance(self.time_basis, CapacityRateTimeBasis)
            else CapacityRateTimeBasis(str(self.time_basis))
        )
        object.__setattr__(self, "time_basis", tb)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))

    @property
    def rate_unit_label(self) -> str:
        if self.time_basis is CapacityRateTimeBasis.PER_ENERGY_UNIT:
            return f"{self.currency}/{self.capacity_unit}"
        return f"{self.currency}/{self.capacity_unit}/{self.time_basis.value}"

    def resolve_rate(self, context: Any) -> tuple[Decimal | None, tuple[str, ...]]:
        val, ok = resolve_linear_input(context, self.rate_key, static_value=self.rate, is_parameter=True)
        if not ok or val is None:
            return None, (self.rate_key or "capacity_rate",)
        if val < Decimal("0"):
            raise ValueError(f"Resolved capacity rate cannot be negative (got {val})")
        return val, ()


@dataclass(frozen=True, kw_only=True)
class BaseCapacityPayoff(NonLinearPayoff):
    """Common immutable base for infrastructure, generation, and market capacity payoffs (Section 22.1)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.PHYSICAL, PayoffCapability.SCALAR}
    )

    currency: str
    capacity_unit: str
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER  # HOLDER = receiver (+1), WRITER = payer (-1)
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        cu = _text(self.capacity_unit, "capacity_unit")
        validate_unit_string(cu)
        object.__setattr__(self, "capacity_unit", cu)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
