"""Typed references shared with Base, Specifications and Observables."""

from dataclasses import dataclass

from ...core.conventions.types import ConventionReference
from ..base.references import BenchmarkReference, GradeReference, LocationReference
from ..base.types import CalendarReference, InstrumentReference, PartyReference
from ..observables.types import CommodityReference
from ..specifications.types import SpecificationReference
from .enums import MarketType
from .exceptions import SpotValidationError
from .identifiers import ObligationId, VenueId


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketReference:
    market_id: str
    market_type: MarketType
    venue_id: VenueId | None = None

    def __post_init__(self):
        if not isinstance(self.market_id, str) or not self.market_id.strip():
            raise SpotValidationError("A market identifier is required")
        object.__setattr__(self, "market_id", self.market_id.strip())
        object.__setattr__(self, "market_type", MarketType(self.market_type))
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", VenueId(self.venue_id))


@dataclass(frozen=True, slots=True, kw_only=True)
class ObligationReference:
    obligation_id: ObligationId

    def __post_init__(self):
        object.__setattr__(self, "obligation_id", ObligationId(self.obligation_id))


__all__ = [
    "BenchmarkReference", "CalendarReference", "CommodityReference", "ConventionReference",
    "GradeReference", "InstrumentReference", "LocationReference", "MarketReference",
    "ObligationReference", "PartyReference", "SpecificationReference",
]
