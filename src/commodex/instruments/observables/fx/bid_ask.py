"""Directional two-sided FX bid/ask quotations (Section 13.1)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .currency_pair import CurrencyPair
from .types import FXBidAskQuote

__all__ = (
    "FXBidAskQuote",
    "create_fx_bid_ask",
    "is_crossed_fx_quote",
    "convert_at_fx_side",
)


def create_fx_bid_ask(
    pair: CurrencyPair | str,
    *,
    bid: Decimal | int | str,
    ask: Decimal | int | str,
    reference_timestamp: datetime,
    provider: str,
    value_date: date | None = None,
    tenor: str = "SPOT",
    fixing_methodology: str | None = None,
    revision: int = 0,
    **kwargs: Any,
) -> FXBidAskQuote:
    """Create a two-sided directional :class:`FXBidAskQuote` without silently swapping crossed sides."""
    return FXBidAskQuote(
        pair=pair,
        bid=bid,  # type: ignore[arg-type]
        ask=ask,  # type: ignore[arg-type]
        reference_timestamp=reference_timestamp,
        provider=provider,
        value_date=value_date,
        tenor=tenor,
        fixing_methodology=fixing_methodology,
        revision=revision,
        **kwargs,
    )


def is_crossed_fx_quote(quote: FXBidAskQuote) -> bool:
    if not isinstance(quote, FXBidAskQuote):
        raise TypeError("quote must be an FXBidAskQuote")
    return quote.is_crossed


def convert_at_fx_side(
    quote: FXBidAskQuote,
    *,
    base_amount: Decimal,
    side: str,
    allow_crossed: bool = False,
) -> Decimal:
    """Convert ``base_amount`` into quote currency at ``'bid'`` (selling base) or ``'ask'`` (buying base)."""
    if not isinstance(quote, FXBidAskQuote):
        raise TypeError("quote must be an FXBidAskQuote")
    if isinstance(base_amount, (bool, float)) or not isinstance(base_amount, Decimal):
        raise TypeError("base_amount must be a Decimal")
    if quote.is_crossed and not allow_crossed:
        raise ValueError(f"FX quote for {quote.pair} is crossed (bid={quote.bid} > ask={quote.ask})")
    s = side.strip().lower()
    if s == "bid":
        return base_amount * quote.bid
    if s == "ask":
        return base_amount * quote.ask
    raise ValueError(f"side must be 'bid' or 'ask' (got {side!r})")
