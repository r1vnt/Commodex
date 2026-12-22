"""Apply, total and reverse signed settlement adjustments without mutating records.

A :class:`SettlementAdjustment` is signed. A positive amount (or quantity)
increases what the obligation's payer owes its receiver, and a negative one
reduces it. Applying adjustments yields a new obligation. When a cash total
turns negative, the direction flips, as it does when a correction reverses a
variation payment. A physical delivery cannot be reversed by an adjustment, so
a negative physical total is rejected.

Adjustments are matched by ``reference_obligation_id``. Unreferenced
adjustments apply to whichever obligation they are given with. Monetary and
physical components are checked against the obligation's currency or unit, and
mixing is never silent.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from .base import optional_date, optional_text, require_text
from .types import CashObligation, PhysicalObligation, SettlementAdjustment

__all__ = [
    "adjustments_by_obligation",
    "apply_cash_adjustments",
    "apply_quantity_adjustments",
    "reverse_adjustment",
    "total_cash_adjustments",
    "total_quantity_adjustments",
]


def _tuple(adjustments: Iterable[SettlementAdjustment]) -> tuple[SettlementAdjustment, ...]:
    items = tuple(adjustments)
    if not all(isinstance(adj, SettlementAdjustment) for adj in items):
        raise TypeError("adjustments must contain SettlementAdjustment instances")
    return items


def total_cash_adjustments(
    adjustments: Iterable[SettlementAdjustment],
    *,
    currency: str,
    label: str = "Cash settlement",
) -> Decimal:
    """Sum monetary adjustments that must all be in ``currency``.

    Every adjustment must carry an amount: a quantity-only adjustment cannot
    change a cash total. ``label`` names the settlement in error messages.
    """
    target = require_text(currency, "currency")
    total = Decimal(0)
    for adj in _tuple(adjustments):
        if adj.amount is None or adj.currency is None:
            raise ValueError(f"{label} adjustments must carry a monetary amount and currency")
        if adj.currency != target:
            raise ValueError(
                f"Adjustment currency {adj.currency!r} does not match settlement currency {target!r}"
            )
        total += adj.amount
    return total


def total_quantity_adjustments(
    adjustments: Iterable[SettlementAdjustment],
    *,
    quantity_unit: str,
    label: str = "Physical settlement",
) -> Decimal:
    """Sum quantity adjustments that must all be in ``quantity_unit``.

    Convert units with :mod:`commodex.core.units` first.
    """
    target = require_text(quantity_unit, "quantity_unit")
    total = Decimal(0)
    for adj in _tuple(adjustments):
        if adj.quantity is None or adj.quantity_unit is None:
            raise ValueError(f"{label} adjustments must carry a quantity and unit")
        if adj.quantity_unit != target:
            raise ValueError(
                f"Adjustment unit {adj.quantity_unit!r} does not match settlement unit {target!r}"
            )
        total += adj.quantity
    return total


def adjustments_by_obligation(
    adjustments: Iterable[SettlementAdjustment],
) -> Mapping[str | None, tuple[SettlementAdjustment, ...]]:
    """Group by ``reference_obligation_id``. Unreferenced adjustments go under ``None``."""
    grouped: dict[str | None, list[SettlementAdjustment]] = {}
    for adj in _tuple(adjustments):
        grouped.setdefault(adj.reference_obligation_id, []).append(adj)
    return MappingProxyType({k: tuple(v) for k, v in grouped.items()})


def _applicable(obligation_id: str, adjustments: tuple[SettlementAdjustment, ...]) -> None:
    foreign = sorted(
        {a.reference_obligation_id for a in adjustments}
        - {None, obligation_id}  # type: ignore[arg-type]
    )
    if foreign:
        raise ValueError(f"Adjustments reference other obligations {foreign}, not {obligation_id!r}")


def apply_cash_adjustments(
    obligation: CashObligation,
    adjustments: Iterable[SettlementAdjustment],
    *,
    emit_zero: bool = False,
) -> CashObligation | None:
    """Return the obligation with adjustments folded in, or ``None`` if it nets to zero.

    A negative result swaps payer and receiver. The obligation id is kept so
    that downstream instructions still match.
    """
    if not isinstance(obligation, CashObligation):
        raise TypeError("Expected CashObligation")
    items = _tuple(adjustments)
    _applicable(obligation.obligation_id, items)
    signed = obligation.amount + total_cash_adjustments(items, currency=obligation.currency)
    if signed == 0 and not emit_zero:
        return None
    if signed >= 0:
        return replace(obligation, amount=signed)
    return replace(
        obligation, amount=-signed, payer_id=obligation.receiver_id, receiver_id=obligation.payer_id
    )


def apply_quantity_adjustments(
    obligation: PhysicalObligation,
    adjustments: Iterable[SettlementAdjustment],
    *,
    emit_zero: bool = False,
) -> PhysicalObligation | None:
    """Return the delivery with quantity adjustments folded in, or ``None`` at zero.

    Raise ``ValueError`` if adjustments would make the quantity negative.
    """
    if not isinstance(obligation, PhysicalObligation):
        raise TypeError("Expected PhysicalObligation")
    items = _tuple(adjustments)
    _applicable(obligation.obligation_id, items)
    quantity = obligation.quantity + total_quantity_adjustments(items, quantity_unit=obligation.quantity_unit)
    if quantity < 0:
        raise ValueError(
            f"Adjustments reduce {obligation.obligation_id!r} below zero ({quantity}); "
            "a reverse delivery needs its own obligation"
        )
    if quantity == 0 and not emit_zero:
        return None
    return replace(obligation, quantity=quantity)


def reverse_adjustment(
    adjustment: SettlementAdjustment,
    *,
    reason: str,
    adjustment_id: str | None = None,
    effective_date: date | None = None,
) -> SettlementAdjustment:
    """Return an equal and opposite adjustment that cancels ``adjustment``.

    The original stays on record. Its id is kept under ``parameters["reverses"]``.
    """
    if not isinstance(adjustment, SettlementAdjustment):
        raise TypeError("Expected SettlementAdjustment")
    return SettlementAdjustment(
        adjustment_id=optional_text(adjustment_id, "adjustment_id") or f"{adjustment.adjustment_id}:reversal",
        adjustment_type="reversal",
        amount=None if adjustment.amount is None else -adjustment.amount,
        currency=adjustment.currency,
        quantity=None if adjustment.quantity is None else -adjustment.quantity,
        quantity_unit=adjustment.quantity_unit,
        reason=require_text(reason, "reason"),
        effective_date=optional_date(effective_date, "effective_date") or adjustment.effective_date,
        reference_obligation_id=adjustment.reference_obligation_id,
        parameters={"reverses": adjustment.adjustment_id},
    )
