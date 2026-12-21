"""Only confirmed allocations supplied by a customer can form trades."""

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError
from ..references import InstrumentReference, PartyReference


@dataclass(frozen=True, slots=True, kw_only=True)
class Award:
    award_id: str
    instrument: InstrumentReference
    winner: PartyReference
    quantity: Decimal
    unit: str
    price: Decimal
    currency: str
    quotation_unit: str

    def __post_init__(self):
        if not isinstance(self.instrument, InstrumentReference) or not isinstance(self.winner, PartyReference):
            raise SpotValidationError("Expected an instrument and a winning party")
        for name in ("award_id", "unit", "currency", "quotation_unit"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "awarded quantity"))
        object.__setattr__(self, "price", _exact_decimal(self.price, "award price"))
        if self.quantity <= 0:
            raise SpotValidationError("Awarded quantity must be positive")


@dataclass(frozen=True, slots=True, kw_only=True)
class AuctionResult(Award):
    auction_id: str

    def __post_init__(self):
        Award.__post_init__(self)
        object.__setattr__(self, "auction_id", _text(self.auction_id, "auction"))
