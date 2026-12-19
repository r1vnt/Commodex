"""Clean spark spread (power vs gas + carbon allowances) observables (Section 11)."""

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
    "create_observed_clean_spark_spread",
    "derive_clean_spark_spread",
)


def create_observed_clean_spark_spread(
    spread_id: str,
    *,
    value: Decimal | int | str,
    currency: str = "EUR",
    quotation_unit: str = "MWh",
    reference_date: date,
    **kwargs: Any,
) -> SpreadObservation:
    """Create a directly observed clean spark spread quote."""
    kwargs.pop("category", None)
    return create_observed_spread(
        spread_id,
        category=SpreadCategory.CLEAN_SPARK,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        reference_date=reference_date,
        **kwargs,
    )


def derive_clean_spark_spread(
    *,
    spread_id: str,
    power_leg: SpreadLegObservation,
    gas_leg: SpreadLegObservation,
    carbon_leg: SpreadLegObservation,
    emissions_intensity_tco2_per_mwh: Decimal,
    heat_rate: Decimal | None = None,
    thermal_efficiency: Decimal | None = None,
    convention: SpreadQuotationConvention | None = None,
    target_currency: str | None = None,
    target_unit: str = "MWh",
    fx_rates: Mapping[tuple[str, str], Decimal] | None = None,
    adjustments: Sequence[SpreadAdjustment] = (),
    sync_policy: TimingSynchronisationPolicy | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> SpreadObservation:
    """Derive a clean spark spread ``P_power - heat_rate * P_gas - emissions_intensity * P_carbon``."""
    if heat_rate is None and thermal_efficiency is None:
        raise ValueError("Supply either heat_rate or thermal_efficiency")
    if heat_rate is not None and thermal_efficiency is not None:
        raise ValueError("Supply only one of heat_rate or thermal_efficiency")
    if thermal_efficiency is not None:
        if isinstance(thermal_efficiency, (bool, float)) or thermal_efficiency <= 0:
            raise ValueError("thermal_efficiency must be a positive Decimal")
        effective_hr = Decimal("1") / thermal_efficiency
    else:
        assert heat_rate is not None
        if isinstance(heat_rate, (bool, float)) or heat_rate <= 0:
            raise ValueError("heat_rate must be a positive Decimal")
        effective_hr = heat_rate
    if isinstance(emissions_intensity_tco2_per_mwh, (bool, float)) or emissions_intensity_tco2_per_mwh <= 0:
        raise ValueError("emissions_intensity_tco2_per_mwh must be a positive Decimal")

    ccy = target_currency or power_leg.currency
    conv = convention or default_spread_convention(
        SpreadType.CLEAN_SPARK_SPREAD,
        output_quotation_unit=f"{ccy}/{target_unit}",
    )
    meta = dict(metadata or {})
    meta["heat_rate"] = str(effective_hr)
    meta["emissions_intensity_tco2_per_mwh"] = str(emissions_intensity_tco2_per_mwh)
    return derive_spread_from_convention(
        conv,
        {
            "electricity": power_leg,
            "natural_gas": gas_leg,
            "carbon_emissions": carbon_leg,
        },
        spread_id=spread_id,
        target_currency=ccy,
        target_unit=target_unit,
        category=SpreadCategory.CLEAN_SPARK,
        fx_rates=fx_rates,
        unit_factors={
            "natural_gas": effective_hr,
            "carbon_emissions": emissions_intensity_tco2_per_mwh,
        },
        adjustments=adjustments,
        sync_policy=sync_policy,
        metadata=meta,
    )
