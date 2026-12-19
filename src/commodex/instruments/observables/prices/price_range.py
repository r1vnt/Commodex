"""High/low/open/close commodity price range observations."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import PriceRangeObservation

__all__ = ("PriceRangeObservation", "create_price_range")


def create_price_range(
    observable_reference: Any,
    *,
    low: Decimal | int | str,
    high: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    open_price: Decimal | int | str | None = None,
    close_price: Decimal | int | str | None = None,
    **kwargs: Any,
) -> PriceRangeObservation:
    """Create a validated :class:`PriceRangeObservation`."""
    return PriceRangeObservation(
        observable_reference=observable_reference,
        low=low,  # type: ignore[arg-type]
        high=high,  # type: ignore[arg-type]
        currency=currency,
        quotation_unit=quotation_unit,
        open_price=open_price,  # type: ignore[arg-type]
        close_price=close_price,  # type: ignore[arg-type]
        **kwargs,
    )
