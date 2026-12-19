"""Historical volatility observation constructors (Section 14.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .enums import ReturnBasis, VolatilityType
from .types import VolatilityObservation

__all__ = ("create_historical_volatility",)


def create_historical_volatility(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    lookback_days: int,
    return_basis: ReturnBasis | str = ReturnBasis.LOG_RETURN,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> VolatilityObservation:
    """Create a historical rolling-window :class:`VolatilityObservation`."""
    kwargs.pop("volatility_type", None)
    if isinstance(lookback_days, bool) or not isinstance(lookback_days, int) or lookback_days < 2:
        raise ValueError("lookback_days must be an integer >= 2")
    rb = ReturnBasis(str(return_basis).strip().lower())
    merged = dict(metadata or {})
    merged["lookback_days"] = lookback_days
    merged["return_basis"] = rb.value
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        volatility_type=VolatilityType.HISTORICAL,
        metadata=merged,
        **kwargs,
    )
