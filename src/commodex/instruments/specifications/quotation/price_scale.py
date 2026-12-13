"""Reversible quote scaling through Core's exact PriceScale."""

from decimal import Decimal

from ....core.conventions.quotation import (
    PriceScale, from_major_currency_price, to_major_currency_price,
)

US_CENTS = PriceScale.minor("USc", "USD")
GB_PENCE = PriceScale.minor("GBp", "GBP")
BASIS_POINTS = PriceScale.dimensionless("basis points", factor=Decimal("0.0001"))


def normalise_price(price, scale: PriceScale) -> Decimal:
    return to_major_currency_price(price, scale)


def denormalise_price(price, scale: PriceScale) -> Decimal:
    return from_major_currency_price(price, scale)
