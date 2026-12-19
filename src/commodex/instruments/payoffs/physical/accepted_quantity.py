"""Accepted-quantity physical commodity payoff tracking rejected volume separately (Section 18.1 & 18.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import (
    BasePhysicalPayoff,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
)

__all__ = ("AcceptedQuantityPayoff",)


@dataclass(frozen=True, kw_only=True)
class AcceptedQuantityPayoff(BasePhysicalPayoff):
    """Physical payoff invoicing off ``accepted_quantity_key`` and recording any rejected shortfall."""

    accepted_quantity_key: str
    delivered_quantity_key: str | None = None
    contract_price: Decimal | None = None
    price_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "accepted_quantity_key", _text(self.accepted_quantity_key, "accepted_quantity_key"))
        object.__setattr__(self, "quantity_key", self.accepted_quantity_key)
        if self.delivered_quantity_key is not None:
            object.__setattr__(
                self, "delivered_quantity_key", _text(self.delivered_quantity_key, "delivered_quantity_key")
            )
        super().__post_init__()
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("AcceptedQuantityPayoff requires contract_price or price_key")

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), ("quantity_basis=accepted",)

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        base_out = super().evaluate_physical(context)
        if base_out is None:
            return None
        if self.delivered_quantity_key is None:
            return base_out
        deliv, ok_d = resolve_linear_input(context, self.delivered_quantity_key)
        if not ok_d or deliv is None:
            return base_out
        if deliv < base_out.quantity:
            raise ValueError(
                f"accepted_quantity ({base_out.quantity}) cannot exceed delivered_quantity ({deliv})"
            )
        rejected = deliv - base_out.quantity
        if rejected == Decimal("0"):
            return base_out
        rej_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:rejected_quantity",
            kind=PhysicalElementKind.QUANTITY_ADJUSTMENT,
            description="Rejected physical delivery quantity",
            quantity=rejected,
            quantity_unit=self.quantity_unit,
            commodity_reference=self.commodity_reference,
        )
        return PhysicalPayoffOutcome(
            side=base_out.side,
            commodity_reference=base_out.commodity_reference,
            quantity=base_out.quantity,
            quantity_unit=base_out.quantity_unit,
            unit_price=base_out.unit_price,
            price_unit=base_out.price_unit,
            invoice_value=base_out.invoice_value,
            party_cash_flow=base_out.party_cash_flow,
            party_physical_quantity=base_out.party_physical_quantity,
            currency=base_out.currency,
            elements=(*base_out.elements, rej_elem),
            residual_obligations=base_out.residual_obligations,
            diagnostics=(
                *base_out.diagnostics,
                f"delivered_quantity={format(deliv.normalize(), 'f')}",
                f"rejected_quantity={format(rejected.normalize(), 'f')}",
            ),
        )
