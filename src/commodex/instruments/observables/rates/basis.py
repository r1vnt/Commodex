"""Interest-rate basis spread observations (funding margins and tenor/cross-rate spreads, Section 12)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ....core.conventions.day_count import DayCountConvention
from ..enums import ObservationOrigin, ObservationStatus
from .compounding import to_decimal_rate
from .types import (
    CompoundingConvention,
    RateBasisSpreadObservation,
    RateObservation,
    RatePublicationBasis,
    RateQuotingUnit,
)

__all__ = (
    "RateBasisSpreadObservation",
    "create_rate_basis_spread",
    "derive_rate_basis_spread",
)


def create_rate_basis_spread(
    spread_id: str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    quoting_unit: RateQuotingUnit | str = RateQuotingUnit.BASIS_POINTS,
    currency: str,
    long_rate_id: str,
    short_rate_id: str,
    tenor: str,
    day_count_convention: DayCountConvention | str = "ACT/360",
    compounding: CompoundingConvention | str = CompoundingConvention.SIMPLE,
    publication_basis: RatePublicationBasis | str = RatePublicationBasis.MARKET_QUOTED,
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    published_at: datetime | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> RateBasisSpreadObservation:
    """Create a directly observed :class:`RateBasisSpreadObservation`."""
    spread_dec = to_decimal_rate(value, quoting_unit)
    return RateBasisSpreadObservation(
        spread_id=spread_id,
        reference_date=reference_date,
        spread_decimal=spread_dec,
        currency=currency,
        long_rate_id=long_rate_id,
        short_rate_id=short_rate_id,
        tenor=tenor,
        day_count_convention=day_count_convention,
        compounding=compounding,
        publication_basis=publication_basis,
        origin=origin,
        status=status,
        published_at=published_at,
        metadata=metadata if metadata is not None else {},
    )


def derive_rate_basis_spread(
    long_rate: RateObservation,
    short_rate: RateObservation,
    *,
    spread_id: str,
    require_matching_day_count: bool = True,
    require_matching_compounding: bool = True,
) -> RateBasisSpreadObservation:
    """Derive exact basis spread ``long_rate - short_rate`` verifying convention compatibility."""
    if not isinstance(long_rate, RateObservation) or not isinstance(short_rate, RateObservation):
        raise TypeError("long_rate and short_rate must be RateObservation instances")
    if long_rate.currency != short_rate.currency:
        raise ValueError(f"Currency mismatch ({long_rate.currency} vs {short_rate.currency})")
    if long_rate.reference_date != short_rate.reference_date:
        raise ValueError(f"Reference date mismatch ({long_rate.reference_date} vs {short_rate.reference_date})")
    if require_matching_day_count and long_rate.day_count_convention != short_rate.day_count_convention:
        raise ValueError(
            f"Day-count mismatch ({long_rate.day_count_convention!r} vs {short_rate.day_count_convention!r})"
        )
    if require_matching_compounding and long_rate.compounding is not short_rate.compounding:
        raise ValueError(
            f"Compounding mismatch ({long_rate.compounding.value!r} vs {short_rate.compounding.value!r})"
        )

    diff = long_rate.as_decimal_rate - short_rate.as_decimal_rate
    tenor_label = long_rate.tenor if long_rate.tenor == short_rate.tenor else f"{long_rate.tenor}-{short_rate.tenor}"
    return RateBasisSpreadObservation(
        spread_id=spread_id,
        reference_date=long_rate.reference_date,
        spread_decimal=diff,
        currency=long_rate.currency,
        long_rate_id=long_rate.rate_id,
        short_rate_id=short_rate.rate_id,
        tenor=tenor_label,
        day_count_convention=long_rate.day_count_convention,
        compounding=long_rate.compounding,
        publication_basis=RatePublicationBasis.EXTERNALLY_SUPPLIED,
        origin=ObservationOrigin.CALCULATED,
        status=long_rate.status,
        published_at=long_rate.published_at or short_rate.published_at,
    )
