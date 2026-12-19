"""Shared base for pipeline, power transmission, and freight transportation payoffs (Section 22.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import RoundingConfig, _normalize_ccy, validate_contract_multiplier
from ..primitives.dimensional import validate_unit_string
from ..vanilla.base import OptionPositionSide

__all__ = (
    "TransportMode",
    "BaseTransportationPayoff",
)


class TransportMode(StrEnum):
    """Physical commodity transport infrastructure mode."""

    PIPELINE = "pipeline"
    TRANSMISSION = "transmission"
    SHIPPING = "shipping"
    RAIL = "rail"
    TRUCK = "truck"


@dataclass(frozen=True, kw_only=True)
class BaseTransportationPayoff(NonLinearPayoff):
    """Common immutable base for commodity transportation, congestion, and FTR payoffs (Section 22.2)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.PHYSICAL, PayoffCapability.SCALAR}
    )

    currency: str
    quantity_unit: str
    transport_mode: TransportMode = TransportMode.PIPELINE
    source_location: str | None = None
    sink_location: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        qu = _text(self.quantity_unit, "quantity_unit")
        validate_unit_string(qu)
        object.__setattr__(self, "quantity_unit", qu)
        tm = self.transport_mode if isinstance(self.transport_mode, TransportMode) else TransportMode(str(self.transport_mode))
        object.__setattr__(self, "transport_mode", tm)
        if self.source_location is not None:
            object.__setattr__(self, "source_location", _text(self.source_location, "source_location"))
        if self.sink_location is not None:
            object.__setattr__(self, "sink_location", _text(self.sink_location, "sink_location"))
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
