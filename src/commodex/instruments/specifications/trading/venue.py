"""Where an instrument may trade, including bilateral markets."""

from dataclasses import dataclass

from ..identifiers import VenueId
from .enums import MarketType


@dataclass(frozen=True, slots=True)
class TradingVenue:
    market_type: MarketType
    venue_id: VenueId | None = None

    def __post_init__(self):
        object.__setattr__(self, "market_type", MarketType(self.market_type))
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", VenueId(self.venue_id))
