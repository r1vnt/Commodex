"""Executed market volume observation constructors (Section 8.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..types import ObservableId, ObservableReference, ObservationReference, ObservationWindow
from .timestamps import QuoteTimestamps
from .types import VolumeObservation

__all__ = (
    "VolumeObservation",
    "create_volume_observation",
)


def create_volume_observation(
    observable_reference: ObservableReference | ObservationReference | ObservableId | str,
    *,
    quantity: Decimal | int | str,
    unit: str = "lot",
    observation_date: date | None = None,
    observation_window: ObservationWindow | None = None,
    trade_count: int | None = None,
    timestamps: QuoteTimestamps | None = None,
) -> VolumeObservation:
    """Create an immutable :class:`VolumeObservation` for executed market quantity over an interval."""
    return VolumeObservation(
        observable_reference=observable_reference,
        quantity=quantity,  # type: ignore[arg-type]
        unit=unit,
        observation_date=observation_date,
        observation_window=observation_window,
        trade_count=trade_count,
        timestamps=timestamps if timestamps is not None else QuoteTimestamps(),
    )
