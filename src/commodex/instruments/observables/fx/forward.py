"""Forward FX observations and spot+points outright forward derivation (Section 13.1)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .currency_pair import CurrencyPair
from .types import (
    FXForwardPointsObservation,
    FXObservation,
    FXOriginKind,
    FXProvenance,
    FXRateType,
)

__all__ = (
    "create_forward_fx",
    "derive_forward_from_spot_and_points",
)


def create_forward_fx(
    pair: CurrencyPair | str,
    *,
    rate: Decimal | int | str,
    reference_timestamp: datetime,
    value_date: date,
    tenor: str,
    provider: str,
    fixing_methodology: str | None = None,
    revision: int = 0,
    **kwargs: Any,
) -> FXObservation:
    """Create a forward outright :class:`FXObservation` with mandatory ``value_date`` and ``tenor``."""
    if type(value_date) is not date:
        raise TypeError("Forward FX requires an exact civil value_date")
    kwargs.pop("rate_type", None)
    kwargs.pop("origin_kind", None)
    kwargs.pop("origin", None)
    return FXObservation(
        pair=pair,
        rate=rate,  # type: ignore[arg-type]
        rate_type=FXRateType.FORWARD,
        reference_timestamp=reference_timestamp,
        value_date=value_date,
        tenor=tenor,
        provider=provider,
        fixing_methodology=fixing_methodology,
        revision=revision,
        origin=ObservationOrigin.OBSERVED,
        origin_kind=FXOriginKind.LIVE_OBSERVED,
        **kwargs,
    )


def derive_forward_from_spot_and_points(
    spot: FXObservation,
    points: FXForwardPointsObservation,
    *,
    max_timing_mismatch: timedelta | None = None,
) -> FXObservation:
    """Derive outright forward FX ``F = S + points * point_scale`` checking pair and timestamp alignment."""
    if not isinstance(spot, FXObservation):
        raise TypeError("spot must be an FXObservation")
    if not isinstance(points, FXForwardPointsObservation):
        raise TypeError("points must be an FXForwardPointsObservation")
    if spot.pair != points.pair:
        raise ValueError(f"Currency pair mismatch between spot ({spot.pair}) and forward points ({points.pair})")

    mismatch = abs(points.reference_timestamp - spot.reference_timestamp)
    if max_timing_mismatch is not None and mismatch > max_timing_mismatch:
        raise ValueError(
            f"Spot/points timing mismatch ({mismatch}) exceeds max_timing_mismatch ({max_timing_mismatch})"
        )

    outright = spot.rate + points.rate_adjustment
    if outright <= Decimal("0"):
        raise ValueError(f"Derived outright forward FX rate must be positive (got {outright})")

    return FXObservation(
        pair=spot.pair,
        rate=outright,
        rate_type=FXRateType.FORWARD,
        reference_timestamp=max(spot.reference_timestamp, points.reference_timestamp),
        value_date=points.value_date,
        tenor=points.tenor,
        provider=points.provider,
        fixing_methodology=points.fixing_methodology or spot.fixing_methodology,
        revision=max(spot.revision, points.revision),
        origin=ObservationOrigin.CALCULATED,
        origin_kind=FXOriginKind.DERIVED_FORWARD,
        status=points.status,
        provenance=FXProvenance(
            origin_kind=FXOriginKind.DERIVED_FORWARD,
            provider=points.provider,
            fixing_methodology=points.fixing_methodology or spot.fixing_methodology,
            source_pairs=(spot.pair.symbol,),
            timing_mismatch=mismatch,
            notes=f"spot={spot.rate}, points={points.points}, scale={points.point_scale}",
        ),
    )
