"""Strike-quoted volatility observation constructors (Section 14.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .enums import OptionWing, VolatilityQuoteCoordinate
from .types import VolatilityObservation

__all__ = ("create_strike_quoted_volatility",)


def create_strike_quoted_volatility(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    strike: Decimal | int | str,
    expiry: date | str,
    option_wing: OptionWing | str = OptionWing.CALL,
    **kwargs: Any,
) -> VolatilityObservation:
    """Create a strike-quoted :class:`VolatilityObservation`."""
    kwargs.pop("quote_coordinate", None)
    kwargs.pop("coordinate_value", None)
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        quote_coordinate=VolatilityQuoteCoordinate.STRIKE,
        coordinate_value=strike,  # type: ignore[arg-type]
        expiry=expiry,
        option_wing=option_wing,
        **kwargs,
    )
