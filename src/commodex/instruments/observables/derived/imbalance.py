"""Derived gas/power physical imbalance observable (actual - scheduled) (Section 33.1)."""

from __future__ import annotations

from decimal import Decimal

from ....core.units.conversions import convert as core_convert_units
from ....core.units.types import Quantity
from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableKind,
    DerivedObservation,
)

__all__ = (
    "derive_imbalance",
)


def derive_imbalance(
    scheduled: DerivedInputValue,
    actual: DerivedInputValue,
    *,
    derived_id: str,
    observation_id: str,
    sign_convention: str = "actual_minus_scheduled",
) -> DerivedObservation:
    """Derive operational imbalance ``actual - scheduled`` (or ``scheduled - actual``) with explicit sign convention."""
    if actual.unit.strip().lower() == scheduled.unit.strip().lower():
        act_val = actual.value
    else:
        q = core_convert_units(Quantity(actual.value, actual.unit), scheduled.unit)
        act_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    if sign_convention == "actual_minus_scheduled":
        imb = act_val - scheduled.value
        expr = "actual - scheduled"
    elif sign_convention == "scheduled_minus_actual":
        imb = scheduled.value - act_val
        expr = "scheduled - actual"
    else:
        raise ValueError(f"Unsupported sign_convention: {sign_convention!r}")

    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.IMBALANCE,
        inputs_used={"scheduled": scheduled, "actual": actual},
        parameters_used={"sign_convention": sign_convention, "target_unit": scheduled.unit},
        expression_or_formula=expr,
        dependency_order=(scheduled.observable_id, actual.observable_id, derived_id),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=imb,
        unit=scheduled.unit,
        as_of_date=actual.observation_date or scheduled.observation_date,
        timestamp=actual.timestamp or scheduled.timestamp,
        provenance=prov,
    )
