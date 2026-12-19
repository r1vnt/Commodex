"""Quality / grade differential spread observables (Section 11)."""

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
    "create_observed_quality_spread",
    "derive_quality_spread",
)


def create_observed_quality_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed quality/grade differential spread."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.QUALITY,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_quality_spread(
    target_grade_leg: SpreadLegObservation,
    benchmark_grade_leg: SpreadLegObservation,
    *,
    spread_id: str,
    convention: SpreadQuotationConvention | None = None,
    target_currency: str | None = None,
    target_unit: str | None = None,
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    grade_adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a quality spread ``P_target_grade - P_benchmark_grade + adjustments`` under Core's convention."""
    ccy = target_currency or target_grade_leg.currency
    unit = target_unit or target_grade_leg.quotation_unit
    conv = convention or default_spread_convention(
        SpreadType.QUALITY_SPREAD,
        output_quotation_unit=f"{ccy}/{unit}",
    )
    return derive_spread_from_convention(
        conv,
        {"target_grade": target_grade_leg, "benchmark_grade": benchmark_grade_leg},
        spread_id=spread_id,
        target_currency=ccy,
        target_unit=unit,
        category=SpreadCategory.QUALITY,
        fx_rates=fx_rates,
        adjustments=grade_adjustments,
        sync_policy=sync_policy,
        metadata=metadata,
    )
