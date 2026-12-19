"""Open interest observation constructors (Section 8.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..types import ObservableId, ObservableReference, ObservationReference
from .timestamps import QuoteTimestamps
from .types import OpenInterestObservation

__all__ = (
    "OpenInterestObservation",
    "create_open_interest_observation",
)


def create_open_interest_observation(
    observable_reference: ObservableReference | ObservationReference | ObservableId | str,
    *,
    contracts: Decimal | int | str,
    observation_date: date,
    change: Decimal | int | str | None = None,
    unit: str = "lot",
    timestamps: QuoteTimestamps | None = None,
) -> OpenInterestObservation:
    """Create an immutable :class:`OpenInterestObservation` for outstanding contract count."""
    return OpenInterestObservation(
        observable_reference=observable_reference,
        contracts=contracts,  # type: ignore[arg-type]
        observation_date=observation_date,
        change=change,  # type: ignore[arg-type]
        unit=unit,
        timestamps=timestamps if timestamps is not None else QuoteTimestamps(),
    )
