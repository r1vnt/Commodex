"""Generalised industrial commodity processing-margin spread observables (Section 11)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.quotation.enums import SpreadQuotationMode, SpreadType
from ....core.conventions.quotation.spreads import SpreadLegConvention, SpreadQuotationConvention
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
    "create_observed_processing_spread",
    "derive_processing_spread",
)


def create_observed_processing_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed processing-margin spread (e.g. refining, smelting, frac, or petchem margin)."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.PROCESSING,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_processing_spread(
    *,
    spread_id: str,
    output_legs: Sequence[SpreadLegObservation],
    input_legs: Sequence[SpreadLegObservation],
    target_currency: str,
    target_unit: str,
    convention_id: str = "SPREAD-PROCESSING-CUSTOM",
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    unit_factors: Mapping[str, Decimal] | None = None,
    output_divisor: Decimal = Decimal("1"),
    processing_adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a multi-leg industrial processing margin ``(sum outputs - sum inputs) / divisor + adjustments``."""
    outs = tuple(output_legs)
    ins = tuple(input_legs)
    if not outs or not ins:
        raise ValueError("Processing spread requires at least one output leg and at least one input leg")

    conv_legs = [
        SpreadLegConvention(leg.leg_id, "output_product", 1, leg.quotation_unit, ratio=leg.ratio)
        for leg in outs
    ] + [
        SpreadLegConvention(leg.leg_id, "input_feedstock", -1, leg.quotation_unit, ratio=leg.ratio)
        for leg in ins
    ]
    conv = SpreadQuotationConvention(
        convention_id=convention_id,
        version="1",
        spread_type=SpreadType.CRACK_SPREAD,
        quotation_mode=SpreadQuotationMode.DIFFERENCE,
        output_quotation_unit=f"{target_currency}/{target_unit}",
        legs=conv_legs,
        description="Custom industrial commodity processing margin",
    )
    leg_map = {leg.leg_id: leg for leg in (*outs, *ins)}
    return derive_spread_from_convention(
        conv,
        leg_map,
        spread_id=spread_id,
        target_currency=target_currency,
        target_unit=target_unit,
        category=SpreadCategory.PROCESSING,
        fx_rates=fx_rates,
        unit_factors=unit_factors,
        output_divisor=output_divisor,
        adjustments=processing_adjustments,
        sync_policy=sync_policy,
        metadata=metadata,
    )
