"""Externally supplied implied volatility point constructors (Section 14.1 — no IV inversion)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .enums import VolatilityType
from .types import VolatilityObservation

__all__ = ("create_implied_volatility",)


def create_implied_volatility(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    expiry: date | str,
    **kwargs: Any,
) -> VolatilityObservation:
    """Create an externally supplied implied :class:`VolatilityObservation`."""
    kwargs.pop("volatility_type", None)
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        volatility_type=VolatilityType.IMPLIED,
        expiry=expiry,
        **kwargs,
    )
