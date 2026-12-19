"""Derived inventory change observable (closing - opening inventory) (Section 33.1)."""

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
    "derive_inventory_change",
)


def derive_inventory_change(
    opening: DerivedInputValue,
    closing: DerivedInputValue,
    *,
    derived_id: str,
    observation_id: str,
) -> DerivedObservation:
    """Derive net inventory change ``closing - opening`` in ``opening.unit`` (positive = build, negative = draw)."""
    if closing.unit.strip().lower() == opening.unit.strip().lower():
        close_val = closing.value
    else:
        q = core_convert_units(Quantity(closing.value, closing.unit), opening.unit)
        close_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    change = close_val - opening.value
    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.INVENTORY_BALANCE,
        inputs_used={"opening": opening, "closing": closing},
        parameters_used={"target_unit": opening.unit},
        expression_or_formula="closing - opening",
        dependency_order=(opening.observable_id, closing.observable_id, derived_id),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=change,
        unit=opening.unit,
        as_of_date=closing.observation_date or opening.observation_date,
        timestamp=closing.timestamp or opening.timestamp,
        provenance=prov,
    )
