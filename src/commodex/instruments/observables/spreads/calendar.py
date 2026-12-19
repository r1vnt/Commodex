"""Calendar (inter-delivery / time) spread observables (Section 11)."""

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
    "create_observed_calendar_spread",
    "derive_calendar_spread",
)


def create_observed_calendar_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed calendar spread (e.g. exchange-quoted M1-M2 time spread)."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.CALENDAR,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_calendar_spread(
    near_leg: SpreadLegObservation,
    far_leg: SpreadLegObservation,
    *,
    spread_id: str,
    convention: SpreadQuotationConvention | None = None,
    target_currency: str | None = None,
    target_unit: str | None = None,
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a calendar spread ``P_near - P_far`` governed by Core's ``CALENDAR_SPREAD`` convention."""
    ccy = target_currency or near_leg.currency
    unit = target_unit or near_leg.quotation_unit
    conv = convention or default_spread_convention(
        SpreadType.CALENDAR_SPREAD,
        output_quotation_unit=f"{ccy}/{unit}",
    )
    return derive_spread_from_convention(
        conv,
        {"near_period": near_leg, "far_period": far_leg},
        spread_id=spread_id,
        target_currency=ccy,
        target_unit=unit,
        category=SpreadCategory.CALENDAR,
        fx_rates=fx_rates,
        adjustments=adjustments,
        sync_policy=sync_policy,
        metadata=metadata,
    )
