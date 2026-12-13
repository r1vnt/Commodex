"""Advance payment and prepayment conventions (payment prior to delivery)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import PaymentAnchorType
from .payment_lags import PaymentLagRule

__all__ = ["PrepaymentRule"]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite() or result <= 0 or result > Decimal(1):
        raise ValueError(f"{name} must be in (0, 1]")
    return result


@dataclass(frozen=True, slots=True)
class PrepaymentRule:
    """Contractual advance payment terms requiring payment ahead of delivery."""

    prepayment_fraction: Decimal = Decimal(1)
    anchor: PaymentAnchorType | str = PaymentAnchorType.DELIVERY_DATE
    lag_rule: PaymentLagRule | None = None
    refundable_on_seller_default: bool = True
    offset_against_final_invoice: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "prepayment_fraction",
            _decimal(self.prepayment_fraction, "prepayment_fraction"),
        )
        object.__setattr__(self, "anchor", PaymentAnchorType(self.anchor))
        if self.lag_rule is not None:
            if not isinstance(self.lag_rule, PaymentLagRule):
                raise TypeError("lag_rule must be a PaymentLagRule")
            if self.lag_rule.days > 0 and self.anchor is PaymentAnchorType.DELIVERY_DATE:
                raise ValueError(
                    "Advance payment anchored to delivery_date must use a non-positive lag (days <= 0)"
                )
        for flag in ("refundable_on_seller_default", "offset_against_final_invoice"):
            if type(getattr(self, flag)) is not bool:
                raise TypeError(f"{flag} must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
