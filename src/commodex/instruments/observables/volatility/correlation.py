"""Pairwise correlation observation constructors (Section 14.2 — no correlation matrix calibration)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .types import CorrelationObservation

__all__ = (
    "CorrelationObservation",
    "create_correlation_observation",
)


def create_correlation_observation(
    correlation_id: str,
    *,
    observable_a: str,
    observable_b: str,
    reference_date: date,
    value: Decimal | int | str,
    **kwargs: Any,
) -> CorrelationObservation:
    """Create an externally supplied pairwise :class:`CorrelationObservation` bounded in ``[-1, 1]``."""
    return CorrelationObservation(
        correlation_id=correlation_id,
        observable_a=observable_a,
        observable_b=observable_b,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        **kwargs,
    )
