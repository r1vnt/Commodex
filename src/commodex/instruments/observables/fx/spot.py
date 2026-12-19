"""Spot FX observation constructors (Section 13.1)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .currency_pair import CurrencyPair
from .types import FXObservation, FXOriginKind, FXRateType

__all__ = ("create_spot_fx",)


def create_spot_fx(
    pair: CurrencyPair | str,
    *,
    rate: Decimal | int | str,
    reference_timestamp: datetime,
    provider: str,
    value_date: date | None = None,
    tenor: str = "SPOT",
    fixing_methodology: str | None = None,
    revision: int = 0,
    **kwargs: Any,
) -> FXObservation:
    """Create a live spot :class:`FXObservation`."""
    kwargs.pop("rate_type", None)
    kwargs.pop("origin_kind", None)
    kwargs.pop("origin", None)
    return FXObservation(
        pair=pair,
        rate=rate,  # type: ignore[arg-type]
        rate_type=FXRateType.SPOT,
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
