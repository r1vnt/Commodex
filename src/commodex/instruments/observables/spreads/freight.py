"""Freight route, vessel-class, and time-charter spread observables (Section 11)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from .derived import derive_simple_spread
from .observed import create_observed_spread
from .types import (
    SpreadAdjustment,
    SpreadCategory,
    SpreadLegObservation,
    SpreadObservation,
    TimingSynchronisationPolicy,
)

__all__ = (
    "create_observed_freight_spread",
    "derive_freight_spread",
)


def create_observed_freight_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str = "USD",
    quotation_unit: str = "day",
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed maritime/freight spread (e.g. route or vessel-class spread)."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.FREIGHT,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_freight_spread(
    long_route_leg: SpreadLegObservation,
    short_route_leg: SpreadLegObservation,
    *,
    spread_id: str,
    target_currency: str | None = None,
    target_unit: str | None = None,
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    unit_factors: Mapping[str, Decimal] | None = None,
    adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    convention_id: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a freight spread ``P_route1 - P_route2 + adjustments`` with unit/FX/timing validation."""
    return derive_simple_spread(
        long_route_leg,
        short_route_leg,
        spread_id=spread_id,
        category=SpreadCategory.FREIGHT,
        target_currency=target_currency,
        target_unit=target_unit,
        fx_rates=fx_rates,
        unit_factors=unit_factors,
        adjustments=adjustments,
        sync_policy=sync_policy,
        convention_id=convention_id,
        metadata=metadata,
    )
