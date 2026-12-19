"""Minimum quantity floor and lesser-of-quantities payoff (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ..primitives.types import _exact_decimal
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = (
    "MinimumQuantityMode",
    "MinimumQuantityPayoff",
)


class MinimumQuantityMode(StrEnum):
    """Contractual floor ``max(Q, Q_min)`` vs lesser-of ``min(Q, Q_limit)``."""

    CONTRACTUAL_FLOOR = "contractual_floor"  # Guaranteed minimum quantity >= floor_quantity
    LESSER_OF = "lesser_of"  # Minimum of inner quantity and bound_quantity


@dataclass(frozen=True, kw_only=True)
class MinimumQuantityPayoff(BaseQuantityPayoff):
    """Applies a contractual minimum quantity floor ``max(Q, Q_min)`` or lesser-of operator."""

    inner_quantity: BaseQuantityPayoff
    minimum_quantity: Decimal
    mode: MinimumQuantityMode = MinimumQuantityMode.CONTRACTUAL_FLOOR

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.inner_quantity, BaseQuantityPayoff):
            raise TypeError("inner_quantity must be a BaseQuantityPayoff")
        if self.inner_quantity.quantity_unit != self.quantity_unit:
            raise ValueError(
                f"inner_quantity unit {self.inner_quantity.quantity_unit!r} does not match {self.quantity_unit!r}"
            )
        mq = _exact_decimal(self.minimum_quantity, "minimum_quantity")
        if mq < Decimal("0"):
            raise ValueError("minimum_quantity must be >= 0")
        object.__setattr__(self, "minimum_quantity", mq)
        m = self.mode if isinstance(self.mode, MinimumQuantityMode) else MinimumQuantityMode(str(self.mode))
        object.__setattr__(self, "mode", m)

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        inner = self.inner_quantity.resolve_quantity(context)
        if not inner.is_complete or inner.quantity is None:
            return QuantityEvaluation(
                is_complete=False,
                is_partial=inner.is_partial,
                unit=self.quantity_unit,
                basis=QuantityBasis.MINIMUM,
                unresolved=inner.unresolved,
            )
        out = (
            max(inner.quantity, self.minimum_quantity)
            if self.mode is MinimumQuantityMode.CONTRACTUAL_FLOOR
            else min(inner.quantity, self.minimum_quantity)
        )
        return QuantityEvaluation(
            is_complete=True,
            quantity=out,
            unit=self.quantity_unit,
            basis=QuantityBasis.MINIMUM,
            diagnostics=(
                f"mode={self.mode.value}",
                f"inner_quantity={format(inner.quantity.normalize(), 'f')}",
                f"minimum_bound={format(self.minimum_quantity.normalize(), 'f')}",
            ),
        )
