"""Deterministic bid-ask spread calculation (Section 8.2)."""

from __future__ import annotations

from decimal import Decimal

from .types import BidAskSpread, MarketQuoteRecord

__all__ = (
    "BidAskSpread",
    "compute_bid_ask_spread",
)

_TWO = Decimal("2")
_ZERO = Decimal("0")


def compute_bid_ask_spread(
    quote: MarketQuoteRecord,
    *,
    allow_crossed: bool = False,
) -> BidAskSpread:
    """Compute exact ``S_bid-ask = P_ask - P_bid`` and ``P_mid = (P_bid + P_ask) / 2``.

    Crossed quotes (``bid > ask``) are never silently swapped or repaired: they raise
    ``ValueError`` by default, or return a signed negative spread with ``is_crossed=True``
    when ``allow_crossed=True``.
    """
    if not isinstance(quote, MarketQuoteRecord):
        raise TypeError("quote must be a MarketQuoteRecord")
    if quote.bid is None or quote.ask is None:
        raise ValueError("Cannot compute bid-ask spread from an incomplete bid/ask quote pair")
    if quote.is_crossed and not allow_crossed:
        raise ValueError(
            f"Cannot compute bid-ask spread on a crossed market quote (bid={quote.bid} > ask={quote.ask}) "
            "unless allow_crossed=True"
        )

    spread = quote.ask - quote.bid
    midpoint = (quote.bid + quote.ask) / _TWO
    relative_spread = (spread / abs(midpoint)) if midpoint != _ZERO else None
    return BidAskSpread(
        bid=quote.bid,
        ask=quote.ask,
        spread=spread,
        midpoint=midpoint,
        relative_spread=relative_spread,
        currency=quote.currency,
        quotation_unit=quote.quotation_unit,
        is_crossed=quote.is_crossed,
        is_locked=quote.is_locked,
    )
