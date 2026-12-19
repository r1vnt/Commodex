"""Carry-forward physical payoff tracking excess-lifted credit reducing future ToP obligations (Section 18.1)."""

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

__all__ = ("CarryForwardPhysicalPayoff",)


@dataclass(frozen=True, kw_only=True)
class CarryForwardPhysicalPayoff(BasePhysicalPayoff):
    """Applies prior carry-forward credit to offset ToP deficiency and banks new excess volume above ``top_threshold``."""

    lifted_quantity_key: str
    top_threshold_quantity: Decimal
    contract_price: Decimal | None = None
    price_key: str | None = None
    carry_forward_balance_key: str = "carry_forward_balance"
    max_carry_forward_cap: Decimal | None = None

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
            raise ValueError("CarryForwardPhysicalPayoff requires contract_price or price_key")
        object.__setattr__(
            self, "carry_forward_balance_key", _text(self.carry_forward_balance_key, "carry_forward_balance_key")
        )
        if self.max_carry_forward_cap is not None:
            mc = _exact_decimal(self.max_carry_forward_cap, "max_carry_forward_cap")
            if mc < Decimal("0"):
                raise ValueError("max_carry_forward_cap must be >= 0")
            object.__setattr__(self, "max_carry_forward_cap", mc)

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.price_key, static_value=self.contract_price, is_parameter=True)
        if not ok or p is None:
            return None, (self.price_key or "contract_price",), ()
        return p, (), ()

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        lifted, q_miss = self._resolve_quantity(context)
        p, p_miss, _ = self._resolve_unit_price(context)
        state = extract_payoff_state(context)
        cf_raw = state.values.get(self.carry_forward_balance_key) if state is not None else None
        if cf_raw is None:
            cf_raw, ok_c = resolve_linear_input(context, self.carry_forward_balance_key, is_parameter=True)
            if not ok_c:
                cf_raw = None
        if q_miss or p_miss or lifted is None or p is None or cf_raw is None:
            return None

        prior_cf = _exact_decimal(cf_raw, self.carry_forward_balance_key)
        if prior_cf < Decimal("0"):
            raise ValueError("carry_forward_balance cannot be negative")

        if lifted >= self.top_threshold_quantity:
            excess = lifted - self.top_threshold_quantity
            new_cf = prior_cf + excess
            if self.max_carry_forward_cap is not None:
                new_cf = min(new_cf, self.max_carry_forward_cap)
            deficiency = Decimal("0")
            cf_used = Decimal("0")
        else:
            raw_def = self.top_threshold_quantity - lifted
            cf_used = min(raw_def, prior_cf)
            deficiency = raw_def - cf_used
            new_cf = prior_cf - cf_used

        invoice_val = apply_rounding((lifted + deficiency) * p, self.rounding, unit=self.currency)
        party_cash = invoice_val * self.side.cash_sign
        party_phys = lifted * self.side.physical_sign

        elements = [
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:commodity",
                kind=PhysicalElementKind.COMMODITY_DELIVERY,
                description="Lifted physical commodity volume",
                quantity=party_phys,
                quantity_unit=self.quantity_unit,
                commodity_reference=self.commodity_reference,
            ),
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:cash_invoice",
                kind=PhysicalElementKind.CASH_PAYMENT,
                description="Invoice after carry-forward credit",
                cash_amount=party_cash,
                currency=self.currency,
            ),
        ]
        residuals: list[PhysicalPayoffElement] = []
        if new_cf > Decimal("0"):
            residuals.append(
                PhysicalPayoffElement(
                    element_id=f"{self.payoff_id}:carry_forward_credit",
                    kind=PhysicalElementKind.CARRY_FORWARD_RIGHT,
                    description="Updated carry-forward volume credit balance",
                    quantity=new_cf,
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
                f"carry_forward_used={format(cf_used.normalize(), 'f')}",
                f"net_deficiency={format(deficiency.normalize(), 'f')}",
                f"new_carry_forward_balance={format(new_cf.normalize(), 'f')}",
            ),
        )
