"""Supplied auction outcomes. Bidding format and pricing rule are independent."""

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text
from ..contracts import AuctionResult
from ..enums import TradeDirection
from ..exceptions import SpotValidationError
from .awards import AwardBatch


class AuctionFormat(StrEnum):
    ASCENDING = "ascending"
    DESCENDING = "descending"
    SEALED_BID = "sealed_bid"


class AuctionPricing(StrEnum):
    UNIFORM_PRICE = "uniform_price"
    PAY_AS_BID = "pay_as_bid"


@dataclass(frozen=True, slots=True, kw_only=True)
class AuctionAwards(AwardBatch):
    auction_id: str
    direction: TradeDirection
    pricing: AuctionPricing
    auction_format: AuctionFormat | None = None

    def __post_init__(self):
        object.__setattr__(self, "auction_id", _text(self.auction_id, "auction"))
        object.__setattr__(self, "direction", TradeDirection(self.direction))
        object.__setattr__(self, "pricing", AuctionPricing(self.pricing))
        if self.auction_format is not None:
            object.__setattr__(self, "auction_format", AuctionFormat(self.auction_format))
        self._validate_batch(self.direction)
        for lot in self.lots:
            for allocation in lot.allocations:
                award = allocation.contract.award
                if not isinstance(award, AuctionResult) or award.auction_id != self.auction_id:
                    raise SpotValidationError("Expected an allocation from the specified auction")
                if self.pricing == AuctionPricing.UNIFORM_PRICE and lot.clearing_price != award.price:
                    raise SpotValidationError("Uniform awards must match the supplied lot clearing price")

    def to_trades(self):
        return self._trades(self.direction)
