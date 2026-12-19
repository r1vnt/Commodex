"""Best bid, best ask, and two-sided quote helpers (Section 8.2)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from ..types import ObservableId, ObservableReference, ObservationReference
from .quote_size import QuoteSize
from .quote_status import QuoteCondition
from .timestamps import QuoteTimestamps
from .types import MarketQuoteRecord

__all__ = (
    "create_bid_ask_quote",
    "is_complete_pair",
    "is_crossed_market",
    "is_locked_market",
    "compute_midpoint",
)

_TWO = Decimal("2")


def create_bid_ask_quote(
    observable_reference: ObservableReference | ObservationReference | ObservableId | str,
    *,
    currency: str,
    quotation_unit: str,
    bid: Decimal | int | str | None = None,
    ask: Decimal | int | str | None = None,
    bid_size: QuoteSize | None = None,
    ask_size: QuoteSize | None = None,
    last_trade_price: Decimal | int | str | None = None,
    last_trade_size: QuoteSize | None = None,
    timestamps: QuoteTimestamps | None = None,
    condition: QuoteCondition | str = QuoteCondition.EXECUTABLE,
    venue_id: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> MarketQuoteRecord:
    """Create an immutable :class:`MarketQuoteRecord` preserving crossed or one-sided inputs without silent repair."""
    return MarketQuoteRecord(
        observable_reference=observable_reference,
        currency=currency,
        quotation_unit=quotation_unit,
        bid=bid,  # type: ignore[arg-type]
        ask=ask,  # type: ignore[arg-type]
        bid_size=bid_size,
        ask_size=ask_size,
        last_trade_price=last_trade_price,  # type: ignore[arg-type]
        last_trade_size=last_trade_size,
        timestamps=timestamps if timestamps is not None else QuoteTimestamps(),
        condition=condition,
        venue_id=venue_id,
        metadata=metadata if metadata is not None else {},
    )


def is_complete_pair(quote: MarketQuoteRecord) -> bool:
    """Return ``True`` if both ``bid`` and ``ask`` are populated."""
    if not isinstance(quote, MarketQuoteRecord):
        raise TypeError("quote must be a MarketQuoteRecord")
    return quote.is_complete_pair


def is_crossed_market(quote: MarketQuoteRecord) -> bool:
    """Return ``True`` if both ``bid`` and ``ask`` are present and ``bid > ask``."""
    if not isinstance(quote, MarketQuoteRecord):
        raise TypeError("quote must be a MarketQuoteRecord")
    return quote.is_crossed


def is_locked_market(quote: MarketQuoteRecord) -> bool:
    """Return ``True`` if both ``bid`` and ``ask`` are present and ``bid == ask``."""
    if not isinstance(quote, MarketQuoteRecord):
        raise TypeError("quote must be a MarketQuoteRecord")
    return quote.is_locked


def compute_midpoint(quote: MarketQuoteRecord, *, allow_crossed: bool = False) -> Decimal:
    """Compute exact midpoint ``P_mid = (P_bid + P_ask) / 2`` without silently repairing crossed or incomplete quotes."""
    if not isinstance(quote, MarketQuoteRecord):
        raise TypeError("quote must be a MarketQuoteRecord")
    if quote.bid is None or quote.ask is None:
        raise ValueError("Cannot compute midpoint from an incomplete bid/ask quote pair")
    if quote.is_crossed and not allow_crossed:
        raise ValueError(
            f"Cannot compute midpoint on a crossed market quote (bid={quote.bid} > ask={quote.ask}) "
            "unless allow_crossed=True"
        )
    return (quote.bid + quote.ask) / _TWO
