"""Excess-delivery physical payoff pricing base and over-tolerance volumes separately (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import (
    BasePhysicalPayoff,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
)

__all__ = ("ExcessDeliveryPayoff",)


@dataclass(frozen=True, kw_only=True)
class ExcessDeliveryPayoff(BasePhysicalPayoff):
    """Prices base delivery up to ``max_contract_quantity`` at ``contract_price`` and excess at ``excess_price``."""

    delivered_quantity_key: str
    max_contract_quantity: Decimal
    contract_price: Decimal | None = None
    price_key: str | None = None
    excess_price: Decimal | None = None
    excess_price_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "delivered_quantity_key", _text(self.delivered_quantity_key, "delivered_quantity_key"))
        object.__setattr__(self, "quantity_key", self.delivered_quantity_key)
        super().__post_init__()
        mcq = _exact_decimal(self.max_contract_quantity, "max_contract_quantity")
        if mcq < Decimal("0"):
            raise ValueError("max_contract_quantity must be >= 0")
        object.__setattr__(self, "max_contract_quantity", mcq)
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("ExcessDeliveryPayoff requires contract_price or price_key")
        if self.excess_price is not None:
            object.__setattr__(self, "excess_price", _exact_decimal(self.excess_price, "excess_price"))
        if self.excess_price_key is not None:
            object.__setattr__(self, "excess_price_key", _text(self.excess_price_key, "excess_price_key"))
        if self.excess_price is None and self.excess_price_key is None:
            raise ValueError("ExcessDeliveryPayoff requires excess_price or excess_price_key")

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), ()

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        deliv, q_miss = self._resolve_quantity(context)
        base_p, p_miss, _ = self._resolve_unit_price(context)
        ex_p, ok_ex = resolve_linear_input(context, self.excess_price_key, static_value=self.excess_price, is_parameter=True)
        if q_miss or p_miss or not ok_ex or deliv is None or base_p is None or ex_p is None:
            return None

        base_qty = min(deliv, self.max_contract_quantity)
        excess_qty = max(deliv - self.max_contract_quantity, Decimal("0"))
        adj_total, adj_elems, a_miss = self._resolve_adjustments(deliv, context)
        if a_miss:
            return None

        invoice_val = apply_rounding(base_qty * base_p + excess_qty * ex_p + adj_total, self.rounding, unit=self.currency)
        party_cash = invoice_val * self.side.cash_sign
        party_phys = deliv * self.side.physical_sign
        elements = [
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:commodity",
                kind=PhysicalElementKind.COMMODITY_DELIVERY,
                description="Total delivered commodity quantity",
                quantity=party_phys,
                quantity_unit=self.quantity_unit,
                commodity_reference=self.commodity_reference,
            ),
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:cash_invoice",
                kind=PhysicalElementKind.CASH_PAYMENT,
                description="Combined base + excess delivery invoice",
                cash_amount=party_cash,
                currency=self.currency,
            ),
        ]
        if excess_qty > Decimal("0"):
            elements.append(
                PhysicalPayoffElement(
                    element_id=f"{self.payoff_id}:excess_quantity",
                    kind=PhysicalElementKind.QUANTITY_ADJUSTMENT,
                    description="Excess delivery above contractual maximum",
                    quantity=excess_qty * self.side.physical_sign,
                    quantity_unit=self.quantity_unit,
                    commodity_reference=self.commodity_reference,
                )
            )
        elements.extend(adj_elems)
        return PhysicalPayoffOutcome(
            side=self.side,
            commodity_reference=self.commodity_reference,
            quantity=deliv,
            quantity_unit=self.quantity_unit,
            unit_price=base_p,
            price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
            invoice_value=invoice_val,
            party_cash_flow=party_cash,
            party_physical_quantity=party_phys,
            currency=self.currency,
            elements=tuple(elements),
            diagnostics=(
                f"base_quantity={format(base_qty.normalize(), 'f')}",
                f"excess_quantity={format(excess_qty.normalize(), 'f')}",
            ),
        )
