"""Maximum quantity cap and greater-of-quantities payoff (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ..primitives.types import _exact_decimal
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = (
    "MaximumQuantityMode",
    "MaximumQuantityPayoff",
)


class MaximumQuantityMode(StrEnum):
    """Contractual cap ``min(Q, Q_max)`` vs greater-of ``max(Q, Q_bound)``."""

    CONTRACTUAL_CAP = "contractual_cap"
    GREATER_OF = "greater_of"


@dataclass(frozen=True, kw_only=True)
class MaximumQuantityPayoff(BaseQuantityPayoff):
    """Applies a contractual maximum quantity cap ``min(Q, Q_max)`` or greater-of operator."""

    inner_quantity: BaseQuantityPayoff
    maximum_quantity: Decimal
    mode: MaximumQuantityMode = MaximumQuantityMode.CONTRACTUAL_CAP

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.inner_quantity, BaseQuantityPayoff):
            raise TypeError("inner_quantity must be a BaseQuantityPayoff")
        if self.inner_quantity.quantity_unit != self.quantity_unit:
            raise ValueError(
                f"inner_quantity unit {self.inner_quantity.quantity_unit!r} does not match {self.quantity_unit!r}"
            )
        mq = _exact_decimal(self.maximum_quantity, "maximum_quantity")
        if mq < Decimal("0"):
            raise ValueError("maximum_quantity must be >= 0")
        object.__setattr__(self, "maximum_quantity", mq)
        m = self.mode if isinstance(self.mode, MaximumQuantityMode) else MaximumQuantityMode(str(self.mode))
        object.__setattr__(self, "mode", m)

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        inner = self.inner_quantity.resolve_quantity(context)
        if not inner.is_complete or inner.quantity is None:
            return QuantityEvaluation(
                is_complete=False,
                is_partial=inner.is_partial,
                unit=self.quantity_unit,
                basis=QuantityBasis.MAXIMUM,
                unresolved=inner.unresolved,
            )
        out = (
            min(inner.quantity, self.maximum_quantity)
            if self.mode is MaximumQuantityMode.CONTRACTUAL_CAP
            else max(inner.quantity, self.maximum_quantity)
        )
        return QuantityEvaluation(
            is_complete=True,
            quantity=out,
            unit=self.quantity_unit,
            basis=QuantityBasis.MAXIMUM,
            diagnostics=(
                f"mode={self.mode.value}",
                f"inner_quantity={format(inner.quantity.normalize(), 'f')}",
                f"maximum_bound={format(self.maximum_quantity.normalize(), 'f')}",
            ),
        )
