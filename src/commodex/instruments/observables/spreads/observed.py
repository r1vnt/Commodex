"""Directly observed market spread constructors and provenance guards (Section 11)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ....core.conventions.quotation.enums import SpreadQuotationMode
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    SpreadCategory,
    SpreadLegObservation,
    SpreadObservation,
    SpreadOriginKind,
    SpreadProvenance,
)

__all__ = (
    "create_observed_spread",
    "ensure_directly_observed_spread",
)


def create_observed_spread(
    spread_id: str,
    *,
    category: SpreadCategory | str,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    reference_date: date,
    quotation_mode: SpreadQuotationMode | str = SpreadQuotationMode.DIFFERENCE,
    observed_at: datetime | None = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    provider_id: str | None = None,
    venue_id: str | None = None,
    convention_id: str | None = None,
    legs: tuple[SpreadLegObservation, ...] = (),
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Create a directly observed (exchange/broker/PRA quoted) :class:`SpreadObservation`."""
    return SpreadObservation(
        spread_id=spread_id,
        category=category,
        value=value,  # type: ignore[arg-type]
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        quotation_mode=quotation_mode,
        origin=ObservationOrigin.OBSERVED,
        origin_kind=SpreadOriginKind.DIRECTLY_OBSERVED,
        status=status,
        observed_at=observed_at,
        published_at=published_at,
        legs=legs,
        provenance=SpreadProvenance(
            origin_kind=SpreadOriginKind.DIRECTLY_OBSERVED,
            convention_id=convention_id,
            provider_id=provider_id,
            venue_id=venue_id,
            leg_observable_ids=tuple(leg.observable_id for leg in legs),
        ),
        metadata=metadata if metadata is not None else {},
    )


def ensure_directly_observed_spread(spread: SpreadObservation) -> SpreadObservation:
    """Guard against leg-derived spreads being treated as directly quoted market spreads."""
    if not isinstance(spread, SpreadObservation):
        raise TypeError("spread must be a SpreadObservation")
    if not spread.is_directly_observed:
        raise ValueError(
            f"Spread {spread.spread_id!r} was derived from legs (origin_kind={spread.origin_kind.value!r}) "
            "and cannot substitute for a directly observed market spread"
        )
    return spread
