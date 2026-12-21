"""Agreed fixed prices and confirmed auction consideration."""

from dataclasses import replace

from ...specifications.quotation.price_units import PriceUnit
from ..contracts.auction import AuctionResult
from ..contracts.fixed_price import fixed_price
from ..exceptions import SpotValidationError


def auction_price(result: AuctionResult):
    if not isinstance(result, AuctionResult):
        raise SpotValidationError("Expected a supplied auction result")
    quote = PriceUnit(result.quotation_unit, result.currency)
    terms = fixed_price(result.price, currency=quote.currency, quotation_unit=quote.quotation_unit)
    return replace(terms, parameters={"pricing_method": "auction", "auction_id": result.auction_id,
                                      "award_id": result.award_id})


__all__ = ["fixed_price", "auction_price"]
