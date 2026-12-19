"""Physical delivery shortfall payoff computing invoice, shortfall compensation, and residual volume (Section 18.1)."""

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

__all__ = ("ShortfallPayoff",)


@dataclass(frozen=True, kw_only=True)
class ShortfallPayoff(BasePhysicalPayoff):
    """Computes delivered invoice plus shortfall penalty/compensation on ``max(min_qty - delivered, 0)``."""

    delivered_quantity_key: str
    minimum_quantity: Decimal
    contract_price: Decimal | None = None
    price_key: str | None = None
    shortfall_rate_per_unit: Decimal = Decimal("0")
    replacement_price_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "delivered_quantity_key", _text(self.delivered_quantity_key, "delivered_quantity_key"))
        object.__setattr__(self, "quantity_key", self.delivered_quantity_key)
        super().__post_init__()
        mq = _exact_decimal(self.minimum_quantity, "minimum_quantity")
        if mq < Decimal("0"):
            raise ValueError("minimum_quantity must be >= 0")
        object.__setattr__(self, "minimum_quantity", mq)
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("ShortfallPayoff requires contract_price or price_key")
        sr = _exact_decimal(self.shortfall_rate_per_unit, "shortfall_rate_per_unit")
        if sr < Decimal("0"):
            raise ValueError("shortfall_rate_per_unit must be >= 0")
        object.__setattr__(self, "shortfall_rate_per_unit", sr)
        if self.replacement_price_key is not None:
            object.__setattr__(self, "replacement_price_key", _text(self.replacement_price_key, "replacement_price_key"))

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), ()

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        deliv, q_miss = self._resolve_quantity(context)
        p, p_miss, _ = self._resolve_unit_price(context)
        if q_miss or p_miss or deliv is None or p is None:
            return None

        shortfall_qty = max(self.minimum_quantity - deliv, Decimal("0"))
        if shortfall_qty > Decimal("0") and self.replacement_price_key is not None:
            rep_p, ok_r = resolve_linear_input(context, self.replacement_price_key)
            if not ok_r or rep_p is None:
                return None
            unit_damages = max(rep_p - p, Decimal("0")) + self.shortfall_rate_per_unit
        else:
            unit_damages = self.shortfall_rate_per_unit

        # Seller owes buyer shortfall damages (reduces net buyer-to-seller invoice or creates credit)
        damages = apply_rounding(shortfall_qty * unit_damages, self.rounding, unit=self.currency)
        base_invoice = apply_rounding(deliv * p, self.rounding, unit=self.currency)
        net_invoice = base_invoice - damages
        party_cash = net_invoice * self.side.cash_sign
        party_phys = deliv * self.side.physical_sign

        elements = [
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:commodity",
                kind=PhysicalElementKind.COMMODITY_DELIVERY,
                description="Actually delivered commodity quantity",
                quantity=party_phys,
                quantity_unit=self.quantity_unit,
                commodity_reference=self.commodity_reference,
            ),
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:cash_invoice",
                kind=PhysicalElementKind.CASH_PAYMENT,
                description="Net invoice after shortfall compensation",
                cash_amount=party_cash,
                currency=self.currency,
            ),
        ]
        residuals: list[PhysicalPayoffElement] = []
        if shortfall_qty > Decimal("0"):
            # Damages flow seller -> buyer (+damages for buyer, -damages for seller)
            damages_party = -damages * self.side.cash_sign
            elements.append(
                PhysicalPayoffElement(
                    element_id=f"{self.payoff_id}:shortfall_damages",
                    kind=PhysicalElementKind.PENALTY,
                    description="Shortfall compensation / liquidated damages",
                    cash_amount=damages_party,
                    currency=self.currency,
                )
            )
            residuals.append(
                PhysicalPayoffElement(
                    element_id=f"{self.payoff_id}:shortfall_volume",
                    kind=PhysicalElementKind.RESIDUAL_PERFORMANCE_OBLIGATION,
                    description="Undelivered shortfall volume",
                    quantity=shortfall_qty,
                    quantity_unit=self.quantity_unit,
                    commodity_reference=self.commodity_reference,
                )
            )

        return PhysicalPayoffOutcome(
            side=self.side,
            commodity_reference=self.commodity_reference,
            quantity=deliv,
            quantity_unit=self.quantity_unit,
            unit_price=p,
            price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
            invoice_value=net_invoice,
            party_cash_flow=party_cash,
            party_physical_quantity=party_phys,
            currency=self.currency,
            elements=tuple(elements),
            residual_obligations=tuple(residuals),
            diagnostics=(
                f"shortfall_quantity={format(shortfall_qty.normalize(), 'f')}",
                f"shortfall_damages={format(damages.normalize(), 'f')}",
            ),
        )
