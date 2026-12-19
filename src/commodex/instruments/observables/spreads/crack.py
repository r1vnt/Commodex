"""Petroleum crack spread observables governed by Core's CRACK_SPREAD convention (Section 11)."""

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
    "create_observed_crack_spread",
    "derive_crack_spread",
)


def create_observed_crack_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str = "USD",
    quotation_unit: str = "bbl",
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed refinery crack spread quote."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.CRACK,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_crack_spread(
    *,
    spread_id: str,
    crude_leg: SpreadLegObservation,
    gasoline_leg: SpreadLegObservation,
    distillate_leg: SpreadLegObservation,
    convention: SpreadQuotationConvention | None = None,
    target_currency: str = "USD",
    target_unit: str = "bbl",
    per_barrel_divisor: Decimal = Decimal("3"),
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    unit_factors: Mapping[str, Decimal] | None = None,
    adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a 3:2:1 (or custom convention) crack spread per barrel of crude feedstock."""
    conv = convention or default_spread_convention(
        SpreadType.CRACK_SPREAD,
        output_quotation_unit=f"{target_currency}/{target_unit}",
    )
    return derive_spread_from_convention(
        conv,
        {
            "gasoline": gasoline_leg,
            "distillate": distillate_leg,
            "crude_oil": crude_leg,
        },
        spread_id=spread_id,
        target_currency=target_currency,
        target_unit=target_unit,
        category=SpreadCategory.CRACK,
        fx_rates=fx_rates,
        unit_factors=unit_factors,
        output_divisor=per_barrel_divisor,
        adjustments=adjustments,
        sync_policy=sync_policy,
        metadata=metadata,
    )
