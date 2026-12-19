"""Fixed contractual quantity payoff (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..base import PayoffCapability
from ..linear.base import validate_contract_multiplier
from ..primitives.types import _exact_decimal
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = ("FixedQuantityPayoff",)


@dataclass(frozen=True, kw_only=True)
class FixedQuantityPayoff(BaseQuantityPayoff):
    """Standard fixed physical quantity ``Q = fixed_quantity * contract_multiplier``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.QUANTITY, PayoffCapability.LINEAR}
    )

    fixed_quantity: Decimal
    contract_multiplier: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        super().__post_init__()
        q = _exact_decimal(self.fixed_quantity, "fixed_quantity")
        if not self.allow_negative and q < Decimal("0"):
            raise ValueError(f"fixed_quantity must be >= 0 (got {q})")
        object.__setattr__(self, "fixed_quantity", q)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        total = self.fixed_quantity * self.contract_multiplier
        return QuantityEvaluation(
            is_complete=True,
            quantity=total,
            unit=self.quantity_unit,
            basis=QuantityBasis.FIXED,
        )
