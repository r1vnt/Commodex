"""Shared immutable base and conventions for freight payoffs (Section 23)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import RoundingConfig, _normalize_ccy, validate_contract_multiplier
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide

__all__ = (
    "FreightQuantityBasis",
    "LaytimeTimeUnit",
    "HOURS_PER_DAY",
    "convert_time_duration",
    "convert_time_rate",
    "BaseFreightPayoff",
)

HOURS_PER_DAY = Decimal("24")


class FreightQuantityBasis(StrEnum):
    """Contractual quantity / exposure basis of a freight instrument."""

    DAYS = "days"  # Daily charter / FFA day basis (USD/day * days)
    TONNES = "tonnes"  # Voyage cargo weight basis (USD/t * tonnes)
    WORLDSCALE = "worldscale"  # Worldscale points * flat rate * cargo tonnes
    CARGO_LUMPSUM = "cargo_lumpsum"  # Flat lumpsum voyage freight
    INDEX_POINTS = "index_points"  # Freight index points * multiplier
    BARRELS = "barrels"
    CUBIC_METERS = "cubic_meters"
    TEU = "teu"  # Container twenty-foot equivalent units


class LaytimeTimeUnit(StrEnum):
    """Explicit temporal unit for laytime, demurrage, despatch, and delay rates/durations."""

    HOURS = "hours"
    DAYS = "days"


def convert_time_duration(value: Decimal, source: LaytimeTimeUnit, target: LaytimeTimeUnit) -> Decimal:
    """Convert an exact duration between HOURS and DAYS without implicit float rounding."""
    v = _exact_decimal(value, "duration")
    if source is target:
        return v
    if source is LaytimeTimeUnit.DAYS and target is LaytimeTimeUnit.HOURS:
        return v * HOURS_PER_DAY
    if source is LaytimeTimeUnit.HOURS and target is LaytimeTimeUnit.DAYS:
        return v / HOURS_PER_DAY
    raise ValueError(f"Unsupported time conversion: {source} -> {target}")


def convert_time_rate(rate: Decimal, source: LaytimeTimeUnit, target: LaytimeTimeUnit) -> Decimal:
    """Convert an exact time-based rate (e.g. USD/day <-> USD/hour)."""
    r = _exact_decimal(rate, "rate")
    if source is target:
        return r
    if source is LaytimeTimeUnit.DAYS and target is LaytimeTimeUnit.HOURS:
        return r / HOURS_PER_DAY
    if source is LaytimeTimeUnit.HOURS and target is LaytimeTimeUnit.DAYS:
        return r * HOURS_PER_DAY
    raise ValueError(f"Unsupported rate conversion: {source} -> {target}")


@dataclass(frozen=True, kw_only=True)
class BaseFreightPayoff(NonLinearPayoff):
    """Common immutable base for freight derivatives, charters, and shipping performance payoffs (Section 23)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.PHYSICAL, PayoffCapability.SCALAR}
    )

    currency: str
    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.DAYS
    quantity_unit: str = "day"
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        qb = (
            self.quantity_basis
            if isinstance(self.quantity_basis, FreightQuantityBasis)
            else FreightQuantityBasis(str(self.quantity_basis))
        )
        object.__setattr__(self, "quantity_basis", qb)
        qu = _text(self.quantity_unit, "quantity_unit")
        if qu.lower() not in ("teu", "lumpsum", "ws", "index_point"):
            validate_unit_string(qu)
        object.__setattr__(self, "quantity_unit", qu)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
