"""Derived calendar spreads and clean spark/dark margin observables (Section 33.1)."""

from __future__ import annotations

from decimal import Decimal

from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableKind,
    DerivedObservation,
    _exact_decimal,
)

__all__ = (
    "derive_calendar_spread",
    "derive_clean_spark_margin",
)


def derive_calendar_spread(
    near_leg: DerivedInputValue,
    far_leg: DerivedInputValue,
    *,
    derived_id: str,
    observation_id: str,
) -> DerivedObservation:
    """Derive calendar spread ``near_leg - far_leg`` preserving both leg observations in provenance."""
    if near_leg.unit != far_leg.unit:
        raise ValueError(f"Unit mismatch: {near_leg.unit!r} vs {far_leg.unit!r}")
    if near_leg.currency != far_leg.currency:
        raise ValueError(f"Currency mismatch: {near_leg.currency!r} vs {far_leg.currency!r}")

    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.SPREAD,
        inputs_used={"near_leg": near_leg, "far_leg": far_leg},
        expression_or_formula="near_leg - far_leg",
        dependency_order=(near_leg.observable_id, far_leg.observable_id, derived_id),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=near_leg.value - far_leg.value,
        unit=near_leg.unit,
        currency=near_leg.currency,
        as_of_date=near_leg.observation_date or far_leg.observation_date,
        timestamp=near_leg.timestamp or far_leg.timestamp,
        provenance=prov,
    )


def derive_clean_spark_margin(
    power: DerivedInputValue,
    gas: DerivedInputValue,
    carbon: DerivedInputValue,
    *,
    derived_id: str,
    observation_id: str,
    efficiency: Decimal | int | str | None = None,
    heat_rate: Decimal | int | str | None = None,
    carbon_emissions_factor: Decimal | int | str,
    carbon_factor_source: str,
) -> DerivedObservation:
    """Derive clean spark margin ``Power - Gas * HeatRate - Carbon * CarbonFactor``.

    Requires explicit external efficiency/heat_rate and carbon emissions factor (never hardcoded).
    All three input prices must already share ``power.currency``.
    """
    if power.currency != gas.currency or power.currency != carbon.currency:
        raise ValueError(
            f"All inputs must share currency: power={power.currency!r}, gas={gas.currency!r}, carbon={carbon.currency!r}"
        )
    if (efficiency is None) == (heat_rate is None):
        raise ValueError("Provide exactly one of efficiency or heat_rate")
    if efficiency is not None:
        eff = _exact_decimal(efficiency, "efficiency")
        if eff <= Decimal("0") or eff > Decimal("1"):
            raise ValueError(f"efficiency must be in (0, 1] (got {eff})")
        hr = Decimal("1") / eff
    else:
        assert heat_rate is not None
        hr = _exact_decimal(heat_rate, "heat_rate")
        if hr <= Decimal("0"):
            raise ValueError(f"heat_rate must be positive (got {hr})")

    cf = _exact_decimal(carbon_emissions_factor, "carbon_emissions_factor")
    if cf < Decimal("0"):
        raise ValueError("carbon_emissions_factor cannot be negative")

    # Clean spark = P_power - P_gas * HR - P_carbon * (CF_fuel * HR) or CF expressed per MWh_e directly
    # Convention: carbon_emissions_factor is tCO2 per MWh_electric generated
    margin = power.value - (gas.value * hr) - (carbon.value * cf)
    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.CLEAN_SPARK_MARGIN,
        inputs_used={"power": power, "gas": gas, "carbon": carbon},
        parameters_used={
            "heat_rate": str(hr),
            "efficiency": str(efficiency) if efficiency is not None else None,
            "carbon_emissions_factor": str(cf),
            "carbon_factor_source": carbon_factor_source,
        },
        expression_or_formula="power - gas * heat_rate - carbon * carbon_emissions_factor",
        dependency_order=(power.observable_id, gas.observable_id, carbon.observable_id, derived_id),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=margin,
        unit=power.unit,
        currency=power.currency,
        as_of_date=power.observation_date,
        timestamp=power.timestamp,
        provenance=prov,
    )
