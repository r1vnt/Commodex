"""Inventory reconciliation identity ``I_close = I_open + Q_in - Q_out - L + A`` (Section 20.2).

Explicitly reports ``unexplained_variance = observed_closing - calculated_closing`` without
ever silently forcing the observed closing inventory to match the calculated figure.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .types import (
    InventoryLossObservation,
    InventoryObservation,
    InventoryReconciliationResult,
)

__all__ = (
    "InventoryReconciliationResult",
    "reconcile_inventory",
)

_ZERO = Decimal("0")


def _to_unit(value: Decimal | int | str, src_unit: str, dst_unit: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError("Numeric inputs must be Decimal, int, or decimal string")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError("Numeric inputs must be finite")
    if src_unit.strip().lower() == dst_unit.strip().lower():
        return dec
    q = convert_units(Quantity(dec, src_unit), dst_unit)
    return q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))


def reconcile_inventory(
    *,
    opening: InventoryObservation,
    observed_closing: InventoryObservation,
    inflows: Decimal | Quantity | Sequence[Quantity] = Decimal("0"),
    outflows: Decimal | Quantity | Sequence[Quantity] = Decimal("0"),
    losses: Decimal | Quantity | InventoryLossObservation | Sequence[InventoryLossObservation] = Decimal("0"),
    adjustments: Decimal | Quantity = Decimal("0"),
    tolerance: Decimal = Decimal("0"),
    target_unit: str | None = None,
) -> InventoryReconciliationResult:
    """Reconcile ``I_close_calc = I_open + Q_in - Q_out - L + A`` against ``observed_closing``.

    Never mutates or forces ``observed_closing`` to match ``calculated_closing``; reports
    exact ``unexplained_variance = observed_closing - calculated_closing``.
    """
    if not isinstance(opening, InventoryObservation) or not isinstance(observed_closing, InventoryObservation):
        raise TypeError("opening and observed_closing must be InventoryObservation instances")
    if opening.facility_id != observed_closing.facility_id:
        raise ValueError(f"Facility mismatch ({opening.facility_id!r} vs {observed_closing.facility_id!r})")
    if opening.commodity.lower() != observed_closing.commodity.lower():
        raise ValueError(f"Commodity mismatch ({opening.commodity!r} vs {observed_closing.commodity!r})")
    if isinstance(tolerance, (bool, float)) or not isinstance(tolerance, Decimal) or tolerance < _ZERO:
        raise ValueError("tolerance must be a non-negative Decimal")

    unit = target_unit or opening.unit
    i_open = _to_unit(opening.value, opening.unit, unit)
    i_close_obs = _to_unit(observed_closing.value, observed_closing.unit, unit)

    def _sum_qty(item: Any, label: str, *, allow_negative: bool = False) -> Decimal:
        if isinstance(item, Quantity):
            val = _to_unit(item.magnitude, f"{item.units:~}" or str(item.units), unit)
        elif isinstance(item, InventoryLossObservation):
            val = _to_unit(item.value, item.unit, unit)
        elif isinstance(item, (Decimal, int, str)) and not isinstance(item, bool):
            val = _to_unit(item, unit, unit)
        elif isinstance(item, Sequence):
            total = _ZERO
            for elem in item:
                total += _sum_qty(elem, label, allow_negative=allow_negative)
            return total
        else:
            raise TypeError(f"Unsupported type for {label}: {type(item).__name__}")
        if not allow_negative and val < _ZERO:
            raise ValueError(f"{label} cannot be negative (got {val})")
        return val

    q_in = _sum_qty(inflows, "inflows")
    q_out = _sum_qty(outflows, "outflows")
    loss_total = _sum_qty(losses, "losses")
    adj_total = _sum_qty(adjustments, "adjustments", allow_negative=True)

    calc_close = i_open + q_in - q_out - loss_total + adj_total
    variance = i_close_obs - calc_close
    reconciled = abs(variance) <= tolerance

    return InventoryReconciliationResult(
        facility_id=opening.facility_id,
        commodity=opening.commodity,
        unit=unit,
        opening_inventory=i_open,
        inflows=q_in,
        outflows=q_out,
        losses=loss_total,
        adjustments=adj_total,
        calculated_closing=calc_close,
        observed_closing=i_close_obs,
        unexplained_variance=variance,
        is_reconciled=reconciled,
        tolerance=tolerance,
    )
