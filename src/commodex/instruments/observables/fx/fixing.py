"""Contractual FX fixing observations and Core Units FXFixing/FXRateSet bridge (Section 13.1)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from ....core.units.currencies import FXFixing, FXRateSet
from ..enums import ObservationOrigin
from .currency_pair import CurrencyPair
from .types import FXObservation, FXOriginKind, FXRateType

__all__ = (
    "FXFixing",
    "FXRateSet",
    "create_fx_fixing",
    "from_core_fx_fixing",
    "to_core_fx_fixing",
    "to_core_fx_rate_set",
)


def create_fx_fixing(
    pair: CurrencyPair | str,
    *,
    rate: Decimal | int | str,
    reference_timestamp: datetime,
    provider: str,
    fixing_methodology: str,
    value_date: date | None = None,
    tenor: str = "SPOT",
    revision: int = 0,
    **kwargs: Any,
) -> FXObservation:
    """Create an official contractual FX fixing :class:`FXObservation` requiring explicit methodology."""
    if not isinstance(fixing_methodology, str) or not fixing_methodology.strip():
        raise ValueError("Official FX fixing requires a non-empty fixing_methodology")
    kwargs.pop("rate_type", None)
    kwargs.pop("origin_kind", None)
    kwargs.pop("origin", None)
    return FXObservation(
        pair=pair,
        rate=rate,  # type: ignore[arg-type]
        rate_type=FXRateType.FIXING,
        reference_timestamp=reference_timestamp,
        value_date=value_date,
        tenor=tenor,
        provider=provider,
        fixing_methodology=fixing_methodology,
        revision=revision,
        origin=ObservationOrigin.ASSESSED,
        origin_kind=FXOriginKind.OFFICIAL_FIXING,
        **kwargs,
    )


def from_core_fx_fixing(fixing: FXFixing, *, value_date: date | None = None) -> FXObservation:
    """Convert a Core Units :class:`FXFixing` into an :class:`FXObservation`."""
    if not isinstance(fixing, FXFixing):
        raise TypeError("fixing must be a Core Units FXFixing")
    return create_fx_fixing(
        CurrencyPair(fixing.base, fixing.quote),
        rate=fixing.rate,
        reference_timestamp=fixing.timestamp,
        provider=fixing.source,
        fixing_methodology=fixing.methodology,
        tenor=fixing.tenor,
        value_date=value_date,
        valid_until=fixing.valid_until,
    )


def to_core_fx_fixing(observation: FXObservation) -> FXFixing:
    """Convert an :class:`FXObservation` into a Core Units :class:`FXFixing`."""
    if not isinstance(observation, FXObservation):
        raise TypeError("observation must be an FXObservation")
    return observation.to_core_fx_fixing()


def to_core_fx_rate_set(
    observations: Iterable[FXObservation],
    *,
    as_of: datetime,
    max_age: timedelta | None = None,
) -> FXRateSet:
    """Build a coherent Core Units :class:`FXRateSet` from compatible :class:`FXObservation` records."""
    fixings = tuple(to_core_fx_fixing(obs) for obs in observations)
    return FXRateSet(fixings, as_of=as_of, max_age=max_age)
