"""Take-or-pay (ToP) physical supply payoff with deficiency payment and optional make-up right (Section 18.1)."""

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

__all__ = ("TakeOrPayPayoff",)


@dataclass(frozen=True, kw_only=True)
class TakeOrPayPayoff(BasePhysicalPayoff):
    """Buyer pays for taken volume plus Take-or-Pay deficiency on ``max(theta * Q_contract - Q_taken, 0)``."""

    taken_quantity_key: str
    contract_quantity: Decimal
    take_or_pay_fraction: Decimal = Decimal("0.85")  # theta in (0, 1]
    contract_price: Decimal | None = None
    price_key: str | None = None
    deficiency_price_fraction: Decimal = Decimal("1")  # e.g. 1.0 or 0.90 of contract price
    grants_make_up_right: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "taken_quantity_key", _text(self.taken_quantity_key, "taken_quantity_key"))
        object.__setattr__(self, "quantity_key", self.taken_quantity_key)
        super().__post_init__()
        cq = _exact_decimal(self.contract_quantity, "contract_quantity")
        if cq <= Decimal("0"):
            raise ValueError("contract_quantity must be > 0")
        object.__setattr__(self, "contract_quantity", cq)
        tf = _exact_decimal(self.take_or_pay_fraction, "take_or_pay_fraction")
        if tf <= Decimal("0") or tf > Decimal("1"):
            raise ValueError("take_or_pay_fraction must lie in (0, 1]")
        object.__setattr__(self, "take_or_pay_fraction", tf)
        df = _exact_decimal(self.deficiency_price_fraction, "deficiency_price_fraction")
        if df < Decimal("0") or df > Decimal("1"):
            raise ValueError("deficiency_price_fraction must lie in [0, 1]")
        object.__setattr__(self, "deficiency_price_fraction", df)
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("TakeOrPayPayoff requires contract_price or price_key")

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), ()

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        taken, q_miss = self._resolve_quantity(context)
        p, p_miss, _ = self._resolve_unit_price(context)
        if q_miss or p_miss or taken is None or p is None:
            return None

        top_threshold = self.contract_quantity * self.take_or_pay_fraction
        deficiency_qty = max(top_threshold - taken, Decimal("0"))
        taken_invoice = taken * p
        deficiency_payment = deficiency_qty * p * self.deficiency_price_fraction
        total_invoice = apply_rounding(taken_invoice + deficiency_payment, self.rounding, unit=self.currency)

        party_cash = total_invoice * self.side.cash_sign
        party_phys = taken * self.side.physical_sign

        elements = [
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:commodity",
                kind=PhysicalElementKind.COMMODITY_DELIVERY,
                description="Physically taken commodity volume",
                quantity=party_phys,
                quantity_unit=self.quantity_unit,
                commodity_reference=self.commodity_reference,
            ),
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:cash_invoice",
                kind=PhysicalElementKind.CASH_PAYMENT,
                description="Total take-or-pay invoice (taken + deficiency)",
                cash_amount=party_cash,
                currency=self.currency,
            ),
        ]
        residuals: list[PhysicalPayoffElement] = []
        if deficiency_qty > Decimal("0") and self.grants_make_up_right:
            residuals.append(
                PhysicalPayoffElement(
                    element_id=f"{self.payoff_id}:make_up_entitlement",
                    kind=PhysicalElementKind.MAKE_UP_RIGHT,
                    description="Make-up commodity volume entitlement earned from ToP payment",
                    quantity=deficiency_qty,
                    quantity_unit=self.quantity_unit,
                    commodity_reference=self.commodity_reference,
                )
            )

        return PhysicalPayoffOutcome(
            side=self.side,
            commodity_reference=self.commodity_reference,
            quantity=taken,
            quantity_unit=self.quantity_unit,
            unit_price=p,
            price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
            invoice_value=total_invoice,
            party_cash_flow=party_cash,
            party_physical_quantity=party_phys,
            currency=self.currency,
            elements=tuple(elements),
            residual_obligations=tuple(residuals),
            diagnostics=(
                f"top_threshold={format(top_threshold.normalize(), 'f')}",
                f"deficiency_quantity={format(deficiency_qty.normalize(), 'f')}",
                f"deficiency_payment={format(deficiency_payment.normalize(), 'f')}",
            ),
        )
