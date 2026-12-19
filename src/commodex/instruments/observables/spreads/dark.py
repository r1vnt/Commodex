"""Dark spread (power vs coal fuel) observables governed by Core's DARK_SPREAD convention (Section 11)."""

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
    "create_observed_dark_spread",
    "derive_dark_spread",
)


def create_observed_dark_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str = "EUR",
    quotation_unit: str = "MWh",
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed dark spread quote."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.DARK,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_dark_spread(
    *,
    spread_id: str,
    power_leg: SpreadLegObservation,
    coal_leg: SpreadLegObservation,
    coal_tonnes_per_mwh: Decimal | None = None,
    calorific_value_mwh_per_tonne: Decimal | None = None,
    thermal_efficiency: Decimal | None = None,
    convention: SpreadQuotationConvention | None = None,
    target_currency: str | None = None,
    target_unit: str = "MWh",
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a dark spread ``P_power - (coal_tonnes_per_mwh) * P_coal`` with explicit coal conversion & FX."""
    if coal_tonnes_per_mwh is not None:
        if isinstance(coal_tonnes_per_mwh, (bool, float)) or coal_tonnes_per_mwh <= 0:
            raise ValueError("coal_tonnes_per_mwh must be a positive Decimal")
        factor = coal_tonnes_per_mwh
    else:
        if calorific_value_mwh_per_tonne is None or thermal_efficiency is None:
            raise ValueError(
                "Supply either coal_tonnes_per_mwh or both calorific_value_mwh_per_tonne and thermal_efficiency"
            )
        if (
            isinstance(calorific_value_mwh_per_tonne, (bool, float))
            or isinstance(thermal_efficiency, (bool, float))
            or calorific_value_mwh_per_tonne <= 0
            or thermal_efficiency <= 0
        ):
            raise ValueError("calorific_value_mwh_per_tonne and thermal_efficiency must be positive Decimals")
        factor = Decimal("1") / (calorific_value_mwh_per_tonne * thermal_efficiency)

    ccy = target_currency or power_leg.currency
    conv = convention or default_spread_convention(
        SpreadType.DARK_SPREAD,
        output_quotation_unit=f"{ccy}/{target_unit}",
    )
    meta = dict(metadata or {})
    meta["coal_tonnes_per_mwh"] = str(factor)
    return derive_spread_from_convention(
        conv,
        {"electricity": power_leg, "coal": coal_leg},
        spread_id=spread_id,
        target_currency=ccy,
        target_unit=target_unit,
        category=SpreadCategory.DARK,
        fx_rates=fx_rates,
        unit_factors={"coal": factor},
        adjustments=adjustments,
        sync_policy=sync_policy,
        metadata=meta,
    )
