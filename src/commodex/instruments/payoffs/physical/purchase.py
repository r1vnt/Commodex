"""Physical purchase payoff from buyer's perspective: receive ``+Q`` commodity, pay ``-V`` invoice (Section 18.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BasePhysicalPayoff, PhysicalSide

__all__ = ("PhysicalPurchasePayoff",)


@dataclass(frozen=True, kw_only=True)
class PhysicalPurchasePayoff(BasePhysicalPayoff):
    """Physical commodity purchase (buyer receives ``+Q`` and pays ``-Q*P - C``; never ``Q*(S-K)``)."""

    side: PhysicalSide = PhysicalSide.BUYER
    contract_price: Decimal | None = None
    price_key: str | None = None

    def __post_init__(self) -> None:
        if self.side is not PhysicalSide.BUYER:
            raise ValueError("PhysicalPurchasePayoff requires side=PhysicalSide.BUYER")
        super().__post_init__()
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("PhysicalPurchasePayoff requires either contract_price or price_key")

    def get_underlying_references(self) -> tuple[str, ...]:
        refs = [self.commodity_reference]
        if self.price_key is not None:
            refs.append(self.price_key)
        if self.quantity_key is not None:
            refs.append(self.quantity_key)
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        if self.price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:price",
                    dependency_kind="observable",
                    target_reference=self.price_key,
                )
            )
        if self.quantity_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_key,
                )
            )
        return tuple(deps)

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), (f"unit_price={format(p.normalize(), 'f')}",)
