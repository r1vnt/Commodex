"""Make-up physical commodity payoff lifting prior Take-or-Pay make-up balances from ``PayoffState`` (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..state_dependent.base import extract_payoff_state
from .base import (
    BasePhysicalPayoff,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
)

__all__ = ("MakeUpPhysicalPayoff",)


@dataclass(frozen=True, kw_only=True)
class MakeUpPhysicalPayoff(BasePhysicalPayoff):
    """Applies prior make-up volume balance to reduce invoicing on volumes lifted above current ``top_threshold``."""

    lifted_quantity_key: str
    top_threshold_quantity: Decimal
    contract_price: Decimal | None = None
    price_key: str | None = None
    make_up_differential: Decimal = Decimal("0")  # Incremental price paid on make-up volumes (often 0 or delta)
    make_up_balance_key: str = "make_up_balance"

    def __post_init__(self) -> None:
        object.__setattr__(self, "lifted_quantity_key", _text(self.lifted_quantity_key, "lifted_quantity_key"))
        object.__setattr__(self, "quantity_key", self.lifted_quantity_key)
        super().__post_init__()
        tt = _exact_decimal(self.top_threshold_quantity, "top_threshold_quantity")
        if tt < Decimal("0"):
            raise ValueError("top_threshold_quantity must be >= 0")
        object.__setattr__(self, "top_threshold_quantity", tt)
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.contract_price is None and self.price_key is None:
            raise ValueError("MakeUpPhysicalPayoff requires contract_price or price_key")
        object.__setattr__(self, "make_up_differential", _exact_decimal(self.make_up_differential, "make_up_differential"))
        object.__setattr__(self, "make_up_balance_key", _text(self.make_up_balance_key, "make_up_balance_key"))

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), ()

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        lifted, q_miss = self._resolve_quantity(context)
        p, p_miss, _ = self._resolve_unit_price(context)
        state = extract_payoff_state(context)
        bal_raw = state.values.get(self.make_up_balance_key) if state is not None else None
        if bal_raw is None:
            bal_raw, ok_b = resolve_linear_input(context, self.make_up_balance_key, is_parameter=True)
            if not ok_b:
                bal_raw = None
        if q_miss or p_miss or lifted is None or p is None or bal_raw is None:
            return None

        avail_bal = _exact_decimal(bal_raw, self.make_up_balance_key)
        if avail_bal < Decimal("0"):
            raise ValueError("make_up_balance cannot be negative")

        eligible_above_top = max(lifted - self.top_threshold_quantity, Decimal("0"))
        make_up_used = min(eligible_above_top, avail_bal)
        standard_qty = lifted - make_up_used
        remaining_bal = avail_bal - make_up_used

        invoice_val = apply_rounding(
            standard_qty * p + make_up_used * self.make_up_differential, self.rounding, unit=self.currency
        )
        party_cash = invoice_val * self.side.cash_sign
        party_phys = lifted * self.side.physical_sign

        elements = [
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:commodity",
                kind=PhysicalElementKind.COMMODITY_DELIVERY,
                description="Total commodity lifted (standard + make-up)",
                quantity=party_phys,
                quantity_unit=self.quantity_unit,
                commodity_reference=self.commodity_reference,
            ),
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:cash_invoice",
                kind=PhysicalElementKind.CASH_PAYMENT,
                description="Invoice after applying make-up volume",
                cash_amount=party_cash,
                currency=self.currency,
            ),
        ]
        residuals: list[PhysicalPayoffElement] = []
        if remaining_bal > Decimal("0"):
            residuals.append(
                PhysicalPayoffElement(
                    element_id=f"{self.payoff_id}:remaining_make_up",
                    kind=PhysicalElementKind.MAKE_UP_RIGHT,
                    description="Remaining unlifted make-up volume balance",
                    quantity=remaining_bal,
                    quantity_unit=self.quantity_unit,
                    commodity_reference=self.commodity_reference,
                )
            )
        return PhysicalPayoffOutcome(
            side=self.side,
            commodity_reference=self.commodity_reference,
            quantity=lifted,
            quantity_unit=self.quantity_unit,
            unit_price=p,
            price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
            invoice_value=invoice_val,
            party_cash_flow=party_cash,
            party_physical_quantity=party_phys,
            currency=self.currency,
            elements=tuple(elements),
            residual_obligations=tuple(residuals),
            diagnostics=(
                f"make_up_used={format(make_up_used.normalize(), 'f')}",
                f"remaining_make_up_balance={format(remaining_bal.normalize(), 'f')}",
            ),
        )
