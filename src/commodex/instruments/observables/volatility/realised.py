"""Realised volatility observation constructors (Section 14.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .enums import ReturnBasis, VolatilityType
from .types import VolatilityObservation

__all__ = ("create_realised_volatility",)


def create_realised_volatility(
    volatility_id: str,
    *,
    underlying_reference: str,
    reference_date: date,
    value: Decimal | int | str,
    window_start: date | None = None,
    window_end: date | None = None,
    observation_count: int | None = None,
    return_basis: ReturnBasis | str = ReturnBasis.LOG_RETURN,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> VolatilityObservation:
    """Create a realised :class:`VolatilityObservation` with explicit return basis and sampling window metadata."""
    kwargs.pop("volatility_type", None)
    rb = ReturnBasis(str(return_basis).strip().lower())
    merged = dict(metadata or {})
    merged["return_basis"] = rb.value
    if window_start is not None:
        if type(window_start) is not date:
            raise TypeError("window_start must be an exact civil date")
        merged["window_start"] = window_start.isoformat()
    if window_end is not None:
        if type(window_end) is not date:
            raise TypeError("window_end must be an exact civil date")
        merged["window_end"] = window_end.isoformat()
    if observation_count is not None:
        if isinstance(observation_count, bool) or not isinstance(observation_count, int) or observation_count < 2:
            raise ValueError("observation_count must be an integer >= 2")
        merged["observation_count"] = observation_count
    return VolatilityObservation(
        volatility_id=volatility_id,
        underlying_reference=underlying_reference,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        volatility_type=VolatilityType.REALISED,
        metadata=merged,
        **kwargs,
    )
