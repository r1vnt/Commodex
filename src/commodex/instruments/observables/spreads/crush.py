"""Oilseed / soybean crush spread observables governed by Core's CRUSH_SPREAD convention (Section 11)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.quotation.enums import SpreadType
from ....core.conventions.quotation.spreads import SpreadQuotationConvention, default_spread_convention
from .derived import derive_spread_from_convention
from .observed import create_observed_spread
from .types import (
    SpreadAdjustment,
    SpreadCategory,
    SpreadLegObservation,
    SpreadObservation,
    TimingSynchronisationPolicy,
)

__all__ = (
    "create_observed_crush_spread",
    "derive_crush_spread",
)


def create_observed_crush_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str = "USD",
    quotation_unit: str = "bushel",
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed oilseed crush spread quote."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.CRUSH,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_crush_spread(
    *,
    spread_id: str,
    soybean_meal_leg: SpreadLegObservation,
    soybean_oil_leg: SpreadLegObservation,
    soybeans_leg: SpreadLegObservation,
    convention: SpreadQuotationConvention | None = None,
    target_currency: str = "USD",
    target_unit: str = "bushel",
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    unit_factors: Mapping[str, Decimal] | None = None,
    adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a board soybean crush spread (meal + oil outputs vs soybean input) using Core's convention.

    Supply ``unit_factors`` when legs are already quoted in USD/short_ton, USD/lb, or USD/bushel
    (default Core convention converts US cents/lb and US cents/bushel when factors are supplied).
    """
    conv = convention or default_spread_convention(
        SpreadType.CRUSH_SPREAD,
        output_quotation_unit=f"{target_currency}/{target_unit}",
    )
    # Default unit factors for legs already expressed in standard USD units vs minor cents
    defaults = {"soybean_meal": Decimal("1"), "soybean_oil": Decimal("1"), "soybeans": Decimal("1")}
    if unit_factors is not None:
        defaults.update(unit_factors)
    return derive_spread_from_convention(
        conv,
        {
            "soybean_meal": soybean_meal_leg,
            "soybean_oil": soybean_oil_leg,
            "soybeans": soybeans_leg,
        },
        spread_id=spread_id,
        target_currency=target_currency,
        target_unit=target_unit,
        category=SpreadCategory.CRUSH,
        fx_rates=fx_rates,
        unit_factors=defaults,
        adjustments=adjustments,
        sync_policy=sync_policy,
        metadata=metadata,
    )
