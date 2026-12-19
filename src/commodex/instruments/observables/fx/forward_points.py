"""FX forward points constructors and derivation (Section 13.1)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .currency_pair import CurrencyPair
from .types import FXForwardPointsObservation, FXObservation

__all__ = (
    "FXForwardPointsObservation",
    "create_forward_points",
    "derive_forward_points",
)


def create_forward_points(
    pair: CurrencyPair | str,
    *,
    points: Decimal | int | str,
    point_scale: Decimal | int | str = Decimal("0.0001"),
    tenor: str,
    reference_timestamp: datetime,
    provider: str,
    value_date: date | None = None,
    fixing_methodology: str | None = None,
    revision: int = 0,
    **kwargs: Any,
) -> FXForwardPointsObservation:
    """Create a signed :class:`FXForwardPointsObservation`."""
    return FXForwardPointsObservation(
        pair=pair,
        points=points,  # type: ignore[arg-type]
        point_scale=point_scale,  # type: ignore[arg-type]
        tenor=tenor,
        reference_timestamp=reference_timestamp,
        provider=provider,
        value_date=value_date,
        fixing_methodology=fixing_methodology,
        revision=revision,
        **kwargs,
    )


def derive_forward_points(
    spot: FXObservation,
    forward: FXObservation,
    *,
    point_scale: Decimal = Decimal("0.0001"),
    max_timing_mismatch: timedelta | None = None,
) -> FXForwardPointsObservation:
    """Derive exact forward points ``(F - S) / point_scale`` from compatible spot and forward observations."""
    if not isinstance(spot, FXObservation) or not isinstance(forward, FXObservation):
        raise TypeError("spot and forward must be FXObservation instances")
    if spot.pair != forward.pair:
        raise ValueError(f"Currency pair mismatch ({spot.pair} vs {forward.pair})")
    if isinstance(point_scale, (bool, float)) or not isinstance(point_scale, Decimal) or point_scale <= 0:
        raise ValueError("point_scale must be a positive Decimal")
    mismatch = abs(forward.reference_timestamp - spot.reference_timestamp)
    if max_timing_mismatch is not None and mismatch > max_timing_mismatch:
        raise ValueError(
            f"Spot/forward timing mismatch ({mismatch}) exceeds max_timing_mismatch ({max_timing_mismatch})"
        )

    pts = (forward.rate - spot.rate) / point_scale
    return FXForwardPointsObservation(
        pair=forward.pair,
        points=pts,
        point_scale=point_scale,
        tenor=forward.tenor,
        reference_timestamp=max(spot.reference_timestamp, forward.reference_timestamp),
        provider=forward.provider,
        value_date=forward.value_date,
        fixing_methodology=forward.fixing_methodology,
        revision=max(spot.revision, forward.revision),
        origin=ObservationOrigin.CALCULATED,
        status=forward.status,
    )
