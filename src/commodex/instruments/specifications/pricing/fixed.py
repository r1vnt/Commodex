"""Fixed-price specifications distinguishing product templates from trade instances."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.registry import parse_unit
from ..identifiers import _text
from .enums import PricingSpecificationScope

__all__ = [
    "FixedPriceSpecification",
]


def _exact_decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


@dataclass(frozen=True, slots=True)
class FixedPriceSpecification:
    """Declarative fixed-price specification.

    At ``PricingSpecificationScope.PRODUCT`` level, declares currency, quotation unit,
    and pricing constraints without embedding an individual trade's negotiated price.
    At ``PricingSpecificationScope.TRADE`` level, binds the exact contractual ``amount``.
    """

    currency: str
    quotation_unit: str
    amount: Decimal | None = None
    scope: PricingSpecificationScope | str = PricingSpecificationScope.PRODUCT
    allow_negative_price: bool = False
    allow_zero_price: bool = True

    def __post_init__(self) -> None:
        ccy = _text(self.currency, "currency").upper()
        unit = _text(self.quotation_unit, "quotation_unit")
        parse_unit(unit)
        scope = PricingSpecificationScope(self.scope)
        if type(self.allow_negative_price) is not bool:
            raise TypeError("allow_negative_price must be bool")
        if type(self.allow_zero_price) is not bool:
            raise TypeError("allow_zero_price must be bool")

        dec_amount: Decimal | None = None
        if self.amount is not None:
            dec_amount = _exact_decimal(self.amount, "amount")
            if not self.allow_negative_price and dec_amount < 0:
                raise ValueError("Fixed price amount cannot be negative when allow_negative_price=False")
            if not self.allow_zero_price and dec_amount == 0:
                raise ValueError("Fixed price amount cannot be zero when allow_zero_price=False")

        if scope is PricingSpecificationScope.PRODUCT and dec_amount is not None:
            raise ValueError(
                "Reusable product-level FixedPriceSpecification cannot hardcode a trade-specific amount; "
                "use scope=PricingSpecificationScope.TRADE or bind_trade_price()"
            )
        if scope is PricingSpecificationScope.TRADE and dec_amount is None:
            raise ValueError("Trade-level FixedPriceSpecification requires an explicit amount")

        object.__setattr__(self, "currency", ccy)
        object.__setattr__(self, "quotation_unit", unit)
        object.__setattr__(self, "amount", dec_amount)
        object.__setattr__(self, "scope", scope)

    def bind_trade_price(self, amount: Decimal | int) -> FixedPriceSpecification:
        """Create a trade-level fixed-price instance from a reusable product template."""
        return FixedPriceSpecification(
            currency=self.currency,
            quotation_unit=self.quotation_unit,
            amount=_exact_decimal(amount, "amount"),
            scope=PricingSpecificationScope.TRADE,
            allow_negative_price=self.allow_negative_price,
            allow_zero_price=self.allow_zero_price,
        )
