"""Lightweight top-of-book liquidity summary (Section 8.2 — not an order-book engine)."""

from __future__ import annotations

from decimal import Decimal

from .spread import compute_bid_ask_spread
from .types import (
    LiquiditySnapshot,
    MarketQuoteRecord,
    OpenInterestObservation,
    VolumeObservation,
)

__all__ = (
    "LiquiditySnapshot",
    "summarize_liquidity",
)

_ZERO = Decimal("0")


def summarize_liquidity(
    quote: MarketQuoteRecord,
    *,
    volume: VolumeObservation | None = None,
    open_interest: OpenInterestObservation | None = None,
    allow_crossed: bool = False,
) -> LiquiditySnapshot:
    """Summarise top-of-book liquidity from a single :class:`MarketQuoteRecord` and optional volume/OI."""
    if not isinstance(quote, MarketQuoteRecord):
        raise TypeError("quote must be a MarketQuoteRecord")
    if volume is not None and not isinstance(volume, VolumeObservation):
        raise TypeError("volume must be a VolumeObservation or None")
    if open_interest is not None and not isinstance(open_interest, OpenInterestObservation):
        raise TypeError("open_interest must be an OpenInterestObservation or None")

    top_of_book_size: Decimal | None = None
    size_imbalance: Decimal | None = None
    if quote.bid_size is not None and quote.ask_size is not None:
        if (
            quote.bid_size.unit.lower() == quote.ask_size.unit.lower()
            and quote.bid_size.basis == quote.ask_size.basis
        ):
            total = quote.bid_size.amount + quote.ask_size.amount
            top_of_book_size = total
            if total > _ZERO:
                size_imbalance = (quote.bid_size.amount - quote.ask_size.amount) / total
    elif quote.bid_size is not None:
        top_of_book_size = quote.bid_size.amount
    elif quote.ask_size is not None:
        top_of_book_size = quote.ask_size.amount

    spread = None
    if quote.is_complete_pair and (allow_crossed or not quote.is_crossed):
        spread = compute_bid_ask_spread(quote, allow_crossed=allow_crossed)

    return LiquiditySnapshot(
        observable_reference=quote.observable_reference,
        bid_size=quote.bid_size,
        ask_size=quote.ask_size,
        top_of_book_size=top_of_book_size,
        size_imbalance=size_imbalance,
        spread=spread,
        volume=volume,
        open_interest=open_interest,
        is_two_sided=quote.is_complete_pair,
    )
