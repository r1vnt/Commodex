"""Contractual parties from the reporting entity's perspective."""

from dataclasses import dataclass

from ..enums import TradeDirection
from ..exceptions import SpotValidationError
from ..references import PartyReference


@dataclass(frozen=True, slots=True, kw_only=True)
class BilateralTerms:
    buyer: PartyReference
    seller: PartyReference

    def __post_init__(self):
        if not all(isinstance(p, PartyReference) for p in (self.buyer, self.seller)):
            raise SpotValidationError("Buyer and seller must be party references")
        if self.buyer.party_id == self.seller.party_id:
            raise SpotValidationError("Buyer and seller must differ")

    def parties(self, direction: TradeDirection):
        if TradeDirection(direction) == TradeDirection.BUY:
            return self.buyer, self.seller
        return self.seller, self.buyer
