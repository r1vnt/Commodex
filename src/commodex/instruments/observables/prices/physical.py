"""Physical commodity transaction and provisional contractual price observations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationPerspective, ObservationStatus
from .enums import PriceSourceKind, PriceType
from .types import PriceObservation

__all__ = ("create_physical_price", "create_provisional_price")


def create_physical_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    source_kind: PriceSourceKind | str = PriceSourceKind.BILATERAL_TRANSACTION,
    **kwargs: Any,
) -> PriceObservation:
    """Create a physical commodity transaction :class:`PriceObservation`."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.PHYSICAL,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=status,
        source_kind=source_kind,
        origin=ObservationOrigin.OBSERVED,
        perspective=ObservationPerspective.CONTRACTUAL,
        **kwargs,
    )


def create_provisional_price(
    observable_reference: Any,
    *,
    amount: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    observation_date: date | None = None,
    instant: datetime | None = None,
    published_at: datetime | None = None,
    source_kind: PriceSourceKind | str = PriceSourceKind.BILATERAL_TRANSACTION,
    **kwargs: Any,
) -> PriceObservation:
    """Create a provisional contractual pricing input (subject to later finalisation/true-up)."""
    return PriceObservation(
        observable_reference=observable_reference,
        amount=amount,
        currency=currency,
        quotation_unit=quotation_unit,
        price_type=PriceType.PROVISIONAL,
        observation_date=observation_date,
        instant=instant,
        published_at=published_at,
        status=ObservationStatus.PROVISIONAL,
        source_kind=source_kind,
        origin=ObservationOrigin.ESTIMATED,
        perspective=ObservationPerspective.CONTRACTUAL,
        **kwargs,
    )
