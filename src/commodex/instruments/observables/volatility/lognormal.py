"""Lognormal (Black / Black-76 relative) volatility constructors (Section 14.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .enums import VolatilityModelConvention, VolatilityQuoteScale
from .types import VolatilityObservation

__all__ = ("create_lognormal_volatility",)


def create_lognormal_volatility(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    quote_scale: VolatilityQuoteScale | str = VolatilityQuoteScale.DECIMAL,
    **kwargs: Any,
) -> VolatilityObservation:
    """Create a lognormal (relative) :class:`VolatilityObservation`."""
    kwargs.pop("model_convention", None)
    kwargs.pop("shift", None)
    qs = VolatilityQuoteScale(str(quote_scale).strip().lower())
    if qs not in {VolatilityQuoteScale.DECIMAL, VolatilityQuoteScale.PERCENT}:
        raise ValueError(f"Lognormal volatility requires DECIMAL or PERCENT scale (got {qs.value!r})")
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        model_convention=VolatilityModelConvention.LOGNORMAL,
        quote_scale=qs,
        **kwargs,
    )
