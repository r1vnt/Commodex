"""Normal (Bachelier / price-unit) volatility constructors (Section 14.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .enums import VolatilityModelConvention, VolatilityQuoteScale
from .types import VolatilityObservation

__all__ = ("create_normal_volatility",)


def create_normal_volatility(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    price_unit: str,
    quote_scale: VolatilityQuoteScale | str = VolatilityQuoteScale.PRICE_UNIT_VOLATILITY,
    **kwargs: Any,
) -> VolatilityObservation:
    """Create a normal (price-unit per sqrt(time)) :class:`VolatilityObservation` with mandatory currency and price unit."""
    kwargs.pop("model_convention", None)
    kwargs.pop("shift", None)
    qs = VolatilityQuoteScale(str(quote_scale).strip().lower())
    if qs not in {VolatilityQuoteScale.PRICE_UNIT_VOLATILITY, VolatilityQuoteScale.BASIS_POINTS}:
        raise ValueError(
            f"Normal volatility requires PRICE_UNIT_VOLATILITY or BASIS_POINTS scale (got {qs.value!r})"
        )
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        model_convention=VolatilityModelConvention.NORMAL,
        quote_scale=qs,
        currency=currency,
        price_unit=price_unit,
        **kwargs,
    )
