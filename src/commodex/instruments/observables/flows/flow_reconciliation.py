"""Operational flow reconciliation across nomination, confirmation, metering, and allocation stages (Section 17)."""

from __future__ import annotations

from decimal import Decimal

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .types import FlowObservation, FlowReconciliationReport

__all__ = (
    "FlowReconciliationReport",
    "reconcile_flow_stages",
)


def _norm(obs: FlowObservation | None, unit: str) -> Decimal | None:
    if obs is None:
        return None
    if obs.is_rate:
        raise ValueError(f"Flow {obs.flow_id!r} is a rate observation; convert to interval quantity before reconciling")
    if obs.unit.strip().lower() == unit.strip().lower():
        return obs.value
    mag = convert_units(Quantity(obs.value, obs.unit), unit).magnitude
    return mag if isinstance(mag, Decimal) else Decimal(str(mag))


def reconcile_flow_stages(
    *,
    unit: str,
    nominated: FlowObservation | None = None,
    confirmed: FlowObservation | None = None,
    metered: FlowObservation | None = None,
    allocated: FlowObservation | None = None,
) -> FlowReconciliationReport:
    """Reconcile nominated, confirmed, metered, and allocated quantities in common Core Units."""
    nom_v = _norm(nominated, unit)
    conf_v = _norm(confirmed, unit)
    met_v = _norm(metered, unit)
    alloc_v = _norm(allocated, unit)

    return FlowReconciliationReport(
        unit=unit,
        nominated=nom_v,
        confirmed=conf_v,
        metered=met_v,
        allocated=alloc_v,
        metered_vs_confirmed_delta=(met_v - conf_v) if (met_v is not None and conf_v is not None) else None,
        allocated_vs_nominated_imbalance=(alloc_v - nom_v) if (alloc_v is not None and nom_v is not None) else None,
        allocated_vs_metered_delta=(alloc_v - met_v) if (alloc_v is not None and met_v is not None) else None,
    )
