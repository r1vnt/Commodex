"""Thermal plant heat-rate observations and heat-rate <-> efficiency conversions (Section 19)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .types import HeatRateObservation

__all__ = (
    "HeatRateObservation",
    "create_heat_rate_observation",
    "heat_rate_to_thermal_efficiency",
    "thermal_efficiency_to_heat_rate",
)

_ONE = Decimal("1")
_MMBTU_PER_MWH = Decimal("3.412141633")
_GJ_PER_MWH = Decimal("3.6")


def create_heat_rate_observation(
    heat_rate_id: str,
    *,
    asset_id: str,
    value: Decimal | int | str,
    unit: str = "MWh_th/MWh_e",
    **kwargs: Any,
) -> HeatRateObservation:
    """Create an immutable :class:`HeatRateObservation`."""
    return HeatRateObservation(
        heat_rate_id=heat_rate_id,
        asset_id=asset_id,
        value=value,  # type: ignore[arg-type]
        unit=unit,
        **kwargs,
    )


def heat_rate_to_thermal_efficiency(obs: HeatRateObservation) -> Decimal:
    """Convert a heat rate (``MWh_th/MWh_e``, ``MMBtu/MWh``, ``GJ/MWh``, or ``Btu/kWh``) to decimal thermal efficiency."""
    if not isinstance(obs, HeatRateObservation):
        raise TypeError("obs must be a HeatRateObservation")
    u = obs.unit.strip().lower().replace(" ", "")
    if u in {"mwh_th/mwh_e", "mwh/mwh", "dimensionless"}:
        return _ONE / obs.value
    if u in {"mmbtu/mwh", "mmbtu/mwh_e"}:
        return _MMBTU_PER_MWH / obs.value
    if u in {"btu/kwh", "btu/kwh_e"}:
        return (_MMBTU_PER_MWH * Decimal("1000")) / obs.value
    if u in {"gj/mwh", "gj/mwh_e"}:
        return _GJ_PER_MWH / obs.value
    raise ValueError(f"Unsupported heat-rate unit {obs.unit!r}")


def thermal_efficiency_to_heat_rate(efficiency: Decimal, *, unit: str = "MWh_th/MWh_e") -> Decimal:
    """Convert decimal thermal efficiency ``eta in (0, 1]`` into heat rate in ``unit``."""
    if isinstance(efficiency, (bool, float)) or not isinstance(efficiency, Decimal) or efficiency <= 0:
        raise ValueError("efficiency must be a positive Decimal")
    u = unit.strip().lower().replace(" ", "")
    if u in {"mwh_th/mwh_e", "mwh/mwh", "dimensionless"}:
        return _ONE / efficiency
    if u in {"mmbtu/mwh", "mmbtu/mwh_e"}:
        return _MMBTU_PER_MWH / efficiency
    if u in {"btu/kwh", "btu/kwh_e"}:
        return (_MMBTU_PER_MWH * Decimal("1000")) / efficiency
    if u in {"gj/mwh", "gj/mwh_e"}:
        return _GJ_PER_MWH / efficiency
    raise ValueError(f"Unsupported heat-rate unit {unit!r}")
