"""Delivered-quantity physical commodity payoff (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import BasePhysicalPayoff

__all__ = ("DeliveredQuantityPayoff",)


@dataclass(frozen=True, kw_only=True)
class DeliveredQuantityPayoff(BasePhysicalPayoff):
    """Physical commodity payoff invoicing off observed ``delivered_quantity_key``."""

    delivered_quantity_key: str
    contract_price: Decimal | None = None
    price_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "delivered_quantity_key", _text(self.delivered_quantity_key, "delivered_quantity_key"))
        object.__setattr__(self, "quantity_key", self.delivered_quantity_key)
        super().__post_init__()
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("DeliveredQuantityPayoff requires contract_price or price_key")

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), ("quantity_basis=delivered",)
