"""Open, high, low, close (OHLC) market summary helpers (Section 8.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..types import ObservableId, ObservableReference, ObservationReference, ObservationWindow
from .quote_status import QuoteCondition
from .timestamps import QuoteTimestamps
from .types import OHLCQuote

__all__ = (
    "OHLCQuote",
    "create_ohlc_quote",
    "is_ohlc_consistent",
    "ohlc_range",
)


def create_ohlc_quote(
    observable_reference: ObservableReference | ObservationReference | ObservableId | str,
    *,
    open: Decimal | int | str,
    high: Decimal | int | str,
    low: Decimal | int | str,
    close: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    volume: Decimal | int | str | None = None,
    open_interest: Decimal | int | str | None = None,
    observation_date: date | None = None,
    observation_window: ObservationWindow | None = None,
    timestamps: QuoteTimestamps | None = None,
    condition: QuoteCondition | str = QuoteCondition.CLOSING,
) -> OHLCQuote:
    """Create an immutable :class:`OHLCQuote` without silently clamping inconsistent high/low bounds."""
    return OHLCQuote(
        observable_reference=observable_reference,
        open=open,  # type: ignore[arg-type]
        high=high,  # type: ignore[arg-type]
        low=low,  # type: ignore[arg-type]
        close=close,  # type: ignore[arg-type]
        currency=currency,
        quotation_unit=quotation_unit,
        volume=volume,  # type: ignore[arg-type]
        open_interest=open_interest,  # type: ignore[arg-type]
        observation_date=observation_date,
        observation_window=observation_window,
        timestamps=timestamps if timestamps is not None else QuoteTimestamps(),
        condition=condition,
    )


def is_ohlc_consistent(ohlc: OHLCQuote) -> bool:
    """Return ``True`` iff ``low <= open <= high`` and ``low <= close <= high``."""
    if not isinstance(ohlc, OHLCQuote):
        raise TypeError("ohlc must be an OHLCQuote")
    return ohlc.low <= ohlc.high and ohlc.low <= ohlc.open <= ohlc.high and ohlc.low <= ohlc.close <= ohlc.high


def ohlc_range(ohlc: OHLCQuote, *, allow_inconsistent: bool = False) -> Decimal:
    """Return exact ``high - low`` price range for an :class:`OHLCQuote`."""
    if not isinstance(ohlc, OHLCQuote):
        raise TypeError("ohlc must be an OHLCQuote")
    if not is_ohlc_consistent(ohlc) and not allow_inconsistent:
        raise ValueError(
            f"OHLC quote has inconsistent bounds (open={ohlc.open}, high={ohlc.high}, "
            f"low={ohlc.low}, close={ohlc.close})"
        )
    return ohlc.high - ohlc.low
