"""Rate-to-quantity integration using Core Calendar DST-aware elapsed hours (e.g. MW -> MWh) (Section 32.1)."""

from __future__ import annotations

from decimal import Decimal

from ....core.calendar.durations import elapsed_hours
from ....core.units.conversions import convert as core_convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from ..types import ObservationWindow
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
)

__all__ = (
    "convert_rate_to_quantity",
)

# Standard rate units mapped to (quantity_unit_per_period, period_hours)
_RATE_UNIT_TABLE: dict[str, tuple[str, Decimal]] = {
    "mw": ("MWh", Decimal("1")),
    "kw": ("kWh", Decimal("1")),
    "gw": ("GWh", Decimal("1")),
    "mwh/h": ("MWh", Decimal("1")),
    "mmbtu/h": ("MMBtu", Decimal("1")),
    "mwh/d": ("MWh", Decimal("24")),
    "mmbtu/d": ("MMBtu", Decimal("24")),
    "bbl/d": ("bbl", Decimal("24")),
    "t/h": ("t", Decimal("1")),
    "t/d": ("t", Decimal("24")),
}


def convert_rate_to_quantity(
    obs: TransformableObservation,
    *,
    interval: ObservationWindow | None = None,
    target_quantity_unit: str | None = None,
    output_id: str | None = None,
) -> TransformableObservation:
    """Integrate a rate observation (e.g. ``MW``, ``bbl/d``) over an eligible interval using Core Calendar durations."""
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")
    win = interval or obs.interval
    if win is None:
        raise ValueError(f"Rate-to-quantity conversion requires an ObservationWindow on {obs.observation_id!r}")

    key = obs.unit.strip().lower()
    if key not in _RATE_UNIT_TABLE:
        raise ValueError(f"Unsupported rate unit for integration: {obs.unit!r}")

    base_qty_unit, basis_hours = _RATE_UNIT_TABLE[key]
    hours = elapsed_hours(win.start, win.end, as_decimal=True)
    raw_qty = obs.value * (hours / basis_hours)

    final_unit = target_quantity_unit or base_qty_unit
    if final_unit.strip().lower() != base_qty_unit.strip().lower():
        q = core_convert_units(Quantity(raw_qty, base_qty_unit), final_unit)
        final_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
    else:
        final_val = raw_qty

    prov = TransformationProvenance(
        transformation_kind=TransformationKind.RATE_TO_QUANTITY,
        source_observation_ids=(obs.observation_id,),
        source_observations=(obs,),
        assumptions={
            "source_rate_unit": obs.unit,
            "elapsed_hours": str(hours),
            "rate_basis_hours": str(basis_hours),
            "target_quantity_unit": final_unit,
            "window_start": win.start.isoformat(),
            "window_end": win.end.isoformat(),
        },
        core_engine_used="core.calendar.durations.elapsed_hours",
        prior_steps=(obs.provenance,) if obs.provenance is not None else (),
    )
    return TransformableObservation(
        observation_id=output_id or f"{obs.observation_id}__qty_{final_unit}",
        value=final_val,
        unit=final_unit,
        currency=None,
        timestamp=win.end,
        observation_date=obs.observation_date,
        interval=win,
        is_rate=False,
        is_additive=True,
        origin=ObservationOrigin.CALCULATED,
        status=obs.status,
        provenance=prov,
    )
