"""Indicative and delayed quote helpers and executability guards (Section 8.2)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from ..types import ObservableId, ObservableReference, ObservationReference
from .quote_size import QuoteSize
from .quote_status import QuoteCondition, is_executable_condition, is_indicative_condition
from .timestamps import QuoteTimestamps
from .types import MarketQuoteRecord

__all__ = (
    "create_indicative_quote",
    "is_indicative_quote",
    "ensure_executable_quote",
)


def create_indicative_quote(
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
    condition: QuoteCondition | str = QuoteCondition.INDICATIVE,
    venue_id: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> MarketQuoteRecord:
    """Create a non-executable indicative, delayed, or unofficial :class:`MarketQuoteRecord`."""
    resolved_condition = QuoteCondition(str(condition).strip().lower())
    if not is_indicative_condition(resolved_condition):
        raise ValueError(
            f"Indicative quote condition must be indicative, delayed, or unofficial (got {resolved_condition.value!r})"
        )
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
        condition=resolved_condition,
        venue_id=venue_id,
        metadata=metadata if metadata is not None else {},
    )


def is_indicative_quote(quote: MarketQuoteRecord) -> bool:
    """Return ``True`` when the quote carries an indicative, delayed, or unofficial condition."""
    if not isinstance(quote, MarketQuoteRecord):
        raise TypeError("quote must be a MarketQuoteRecord")
    return is_indicative_condition(quote.condition)


def ensure_executable_quote(quote: MarketQuoteRecord) -> MarketQuoteRecord:
    """Guard against indicative, delayed, halted, or non-firm quotes being treated as executable."""
    if not isinstance(quote, MarketQuoteRecord):
        raise TypeError("quote must be a MarketQuoteRecord")
    if not is_executable_condition(quote.condition):
        raise ValueError(
            f"Quote for {quote.observable_reference.observable_id!r} has non-executable condition "
            f"{quote.condition.value!r}"
        )
    return quote
