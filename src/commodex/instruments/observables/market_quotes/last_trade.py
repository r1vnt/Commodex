"""Last executed trade quotation constructors (Section 8.2)."""

from __future__ import annotations

from decimal import Decimal

from ..types import ObservableId, ObservableReference, ObservationReference
from .quote_size import QuoteSize
from .quote_status import QuoteCondition
from .timestamps import QuoteTimestamps
from .types import LastTradeQuote

__all__ = (
    "LastTradeQuote",
    "create_last_trade_quote",
)


def create_last_trade_quote(
    observable_reference: ObservableReference | ObservationReference | ObservableId | str,
    *,
    price: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    size: QuoteSize | None = None,
    timestamps: QuoteTimestamps | None = None,
    condition: QuoteCondition | str = QuoteCondition.EXECUTABLE,
    trade_id: str | None = None,
    venue_id: str | None = None,
) -> LastTradeQuote:
    """Create an immutable :class:`LastTradeQuote` for the most recent executed transaction."""
    return LastTradeQuote(
        observable_reference=observable_reference,
        price=price,  # type: ignore[arg-type]
        currency=currency,
        quotation_unit=quotation_unit,
        size=size,
        timestamps=timestamps if timestamps is not None else QuoteTimestamps(),
        condition=condition,
        trade_id=trade_id,
        venue_id=venue_id,
    )
