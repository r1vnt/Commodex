"""Basis (local physical vs reference benchmark/futures) spread observables (Section 11)."""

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
    "create_observed_basis_spread",
    "derive_basis_spread",
)


def create_observed_basis_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed basis spread (e.g. local gas hub basis swap quote)."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.BASIS,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_basis_spread(
    local_leg: SpreadLegObservation,
    reference_benchmark_leg: SpreadLegObservation,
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
    """Derive a basis spread ``P_local - P_reference + adjustments`` under Core's ``BASIS_SPREAD`` convention."""
    ccy = target_currency or local_leg.currency
    unit = target_unit or local_leg.quotation_unit
    conv = convention or default_spread_convention(
        SpreadType.BASIS_SPREAD,
        output_quotation_unit=f"{ccy}/{unit}",
    )
    return derive_spread_from_convention(
        conv,
        {"local_index": local_leg, "reference_benchmark": reference_benchmark_leg},
        spread_id=spread_id,
        target_currency=ccy,
        target_unit=unit,
        category=SpreadCategory.BASIS,
        fx_rates=fx_rates,
        adjustments=adjustments,
        sync_policy=sync_policy,
        metadata=metadata,
    )
