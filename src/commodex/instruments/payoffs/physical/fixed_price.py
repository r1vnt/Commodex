"""Fixed-price physical commodity payoff (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..primitives.types import _exact_decimal
from .base import BasePhysicalPayoff

__all__ = ("FixedPricePhysicalPayoff",)


@dataclass(frozen=True, kw_only=True)
class FixedPricePhysicalPayoff(BasePhysicalPayoff):
    """Physical commodity purchase or sale at an agreed fixed contractual unit price ``P``."""

    fixed_price: Decimal

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "fixed_price", _exact_decimal(self.fixed_price, "fixed_price"))

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        return self.fixed_price, (), ("pricing_basis=fixed", f"unit_price={format(self.fixed_price.normalize(), 'f')}")
