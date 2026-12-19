"""Indicative and model-derived prices (explicitly barred from silently substituting for official fixings)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationPerspective, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_indicative_price", "create_model_derived_price")


def create_indicative_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.PRELIMINARY,
    origin: ObservationOrigin | str = ObservationOrigin.ESTIMATED,
    **kwargs: Any,
) -> PriceObservation:
    """Create a non-binding indicative :class:`PriceObservation` (ineligible as official fixing)."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.INDICATIVE,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=status,
        source_kind=PriceSourceKind.INDICATIVE_QUOTE,
        origin=origin,
        **kwargs,
    )


def create_model_derived_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    model_reference: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    perspective: ObservationPerspective | str = ObservationPerspective.PROJECTED,
    origin: ObservationOrigin | str = ObservationOrigin.SYNTHETIC,
    **kwargs: Any,
) -> PriceObservation:
    """Create a model-generated :class:`PriceObservation` explicitly tagged as ``MODEL_DERIVED``."""
    meta = dict(kwargs.pop("metadata", {}) or {})
    meta["model_reference"] = model_reference
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.INDICATIVE,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=ObservationStatus.PRELIMINARY,
        source_kind=PriceSourceKind.MODEL_DERIVED,
        origin=origin,
        perspective=perspective,
        metadata=meta,
        **kwargs,
    )
