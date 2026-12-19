"""Clean dark spread (power vs coal + carbon allowances) observables (Section 11)."""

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
    "create_observed_clean_dark_spread",
    "derive_clean_dark_spread",
)


def create_observed_clean_dark_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str = "EUR",
    quotation_unit: str = "MWh",
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed clean dark spread quote."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.CLEAN_DARK,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_clean_dark_spread(
    *,
    spread_id: str,
    power_leg: SpreadLegObservation,
    coal_leg: SpreadLegObservation,
    carbon_leg: SpreadLegObservation,
    emissions_intensity_tco2_per_mwh: Decimal,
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
    """Derive a clean dark spread ``P_power - coal_factor * P_coal - emissions_intensity * P_carbon``."""
    if coal_tonnes_per_mwh is not None:
        if isinstance(coal_tonnes_per_mwh, (bool, float)) or coal_tonnes_per_mwh <= 0:
            raise ValueError("coal_tonnes_per_mwh must be a positive Decimal")
        coal_factor = coal_tonnes_per_mwh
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
        coal_factor = Decimal("1") / (calorific_value_mwh_per_tonne * thermal_efficiency)

    if isinstance(emissions_intensity_tco2_per_mwh, (bool, float)) or emissions_intensity_tco2_per_mwh <= 0:
        raise ValueError("emissions_intensity_tco2_per_mwh must be a positive Decimal")

    ccy = target_currency or power_leg.currency
    conv = convention or default_spread_convention(
        SpreadType.CLEAN_DARK_SPREAD,
        output_quotation_unit=f"{ccy}/{target_unit}",
    )
    meta = dict(metadata or {})
    meta["coal_tonnes_per_mwh"] = str(coal_factor)
    meta["emissions_intensity_tco2_per_mwh"] = str(emissions_intensity_tco2_per_mwh)
    return derive_spread_from_convention(
        conv,
        {
            "electricity": power_leg,
            "coal": coal_leg,
            "carbon_emissions": carbon_leg,
        },
        spread_id=spread_id,
        target_currency=ccy,
        target_unit=target_unit,
        category=SpreadCategory.CLEAN_DARK,
        fx_rates=fx_rates,
        unit_factors={
            "coal": coal_factor,
            "carbon_emissions": emissions_intensity_tco2_per_mwh,
        },
        adjustments=adjustments,
        sync_policy=sync_policy,
        metadata=meta,
    )
