"""Entitlement-transfer payoff (warehouse warrants, carbon allowances, RECs, certificates) (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..linear.base import apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import (
    BasePhysicalPayoff,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
)

__all__ = ("EntitlementTransferPayoff",)


@dataclass(frozen=True, kw_only=True)
class EntitlementTransferPayoff(BasePhysicalPayoff):
    """Transfer of transferable commodity entitlements (warrants, EUAs, RECs) paired with contractual cash payment."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.PHYSICAL,
            PayoffCapability.ENTITLEMENT,
            PayoffCapability.COMPOSITE,
        }
    )

    registry_reference: str
    contract_price: Decimal | None = None
    price_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("EntitlementTransferPayoff requires contract_price or price_key")

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), (f"registry={self.registry_reference}",)

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        qty, q_miss = self._resolve_quantity(context)
        p, p_miss, p_diags = self._resolve_unit_price(context)
        if q_miss or p_miss or qty is None or p is None:
            return None
        adj_total, adj_elems, a_miss = self._resolve_adjustments(qty, context)
        if a_miss:
            return None

        invoice_val = apply_rounding(qty * p + adj_total, self.rounding, unit=self.currency)
        party_cash = invoice_val * self.side.cash_sign
        party_ent = qty * self.side.physical_sign

        ent_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:entitlement",
            kind=PhysicalElementKind.ENTITLEMENT_TRANSFER,
            description=f"Registry transfer via {self.registry_reference}",
            quantity=party_ent,
            quantity_unit=self.quantity_unit,
            commodity_reference=self.commodity_reference,
        )
        cash_elem = PhysicalPayoffElement(
            element_id=f"{self.payoff_id}:cash_invoice",
            kind=PhysicalElementKind.CASH_PAYMENT,
            description="Entitlement purchase/sale payment",
            cash_amount=party_cash,
            currency=self.currency,
        )
        return PhysicalPayoffOutcome(
            side=self.side,
            commodity_reference=self.commodity_reference,
            quantity=qty,
            quantity_unit=self.quantity_unit,
            unit_price=p,
            price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
            invoice_value=invoice_val,
            party_cash_flow=party_cash,
            party_physical_quantity=party_ent,
            currency=self.currency,
            elements=(ent_elem, cash_elem, *adj_elems),
            diagnostics=p_diags,
        )
