"""Shifted lognormal volatility constructors (Section 14.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .enums import VolatilityModelConvention, VolatilityQuoteScale
from .types import VolatilityObservation

__all__ = ("create_shifted_lognormal_volatility",)


def create_shifted_lognormal_volatility(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    shift: Decimal | int | str,
    quote_scale: VolatilityQuoteScale | str = VolatilityQuoteScale.DECIMAL,
    **kwargs: Any,
) -> VolatilityObservation:
    """Create a shifted-lognormal :class:`VolatilityObservation` with mandatory explicit shift displacement."""
    kwargs.pop("model_convention", None)
    qs = VolatilityQuoteScale(str(quote_scale).strip().lower())
    if qs not in {VolatilityQuoteScale.DECIMAL, VolatilityQuoteScale.PERCENT}:
        raise ValueError(f"Shifted lognormal volatility requires DECIMAL or PERCENT scale (got {qs.value!r})")
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        model_convention=VolatilityModelConvention.SHIFTED_LOGNORMAL,
        quote_scale=qs,
        shift=shift,  # type: ignore[arg-type]
        **kwargs,
    )
