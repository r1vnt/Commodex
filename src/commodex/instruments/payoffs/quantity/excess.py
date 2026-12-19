"""Excess quantity ``Q_exc = max(Q_delivered - Q_max, 0)`` above contractual limits (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..primitives.types import _exact_decimal
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = (
    "compute_excess_quantity",
    "ExcessQuantityPayoff",
)


def compute_excess_quantity(delivered_quantity: Decimal, maximum_quantity: Decimal) -> Decimal:
    """Compute delivery above contractual limit ``Q_exc = max(Q_delivered - Q_max, 0)``."""
    q_del = _exact_decimal(delivered_quantity, "delivered_quantity")
    q_max = _exact_decimal(maximum_quantity, "maximum_quantity")
    if q_del < Decimal("0") or q_max < Decimal("0"):
        raise ValueError("delivered_quantity and maximum_quantity must be >= 0")
    return max(q_del - q_max, Decimal("0"))


@dataclass(frozen=True, kw_only=True)
class ExcessQuantityPayoff(BaseQuantityPayoff):
    """Extracts excess physical quantity ``max(Q_delivered - Q_max, 0)`` above contractual maximum."""

    delivered_quantity: BaseQuantityPayoff
    maximum_quantity: Decimal

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.delivered_quantity, BaseQuantityPayoff):
            raise TypeError("delivered_quantity must be a BaseQuantityPayoff")
        if self.delivered_quantity.quantity_unit != self.quantity_unit:
            raise ValueError("delivered_quantity unit must match quantity_unit")
        mq = _exact_decimal(self.maximum_quantity, "maximum_quantity")
        if mq < Decimal("0"):
            raise ValueError("maximum_quantity must be >= 0")
        object.__setattr__(self, "maximum_quantity", mq)

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        deliv = self.delivered_quantity.resolve_quantity(context)
        if not deliv.is_complete or deliv.quantity is None:
            return QuantityEvaluation(
                is_complete=False,
                is_partial=deliv.is_partial,
                unit=self.quantity_unit,
                basis=QuantityBasis.EXCESS,
                unresolved=deliv.unresolved,
            )
        q_exc = compute_excess_quantity(deliv.quantity, self.maximum_quantity)
        return QuantityEvaluation(
            is_complete=True,
            quantity=q_exc,
            unit=self.quantity_unit,
            basis=QuantityBasis.EXCESS,
            diagnostics=(
                f"delivered_quantity={format(deliv.quantity.normalize(), 'f')}",
                f"maximum_quantity={format(self.maximum_quantity.normalize(), 'f')}",
                f"excess_quantity={format(q_exc.normalize(), 'f')}",
            ),
        )
