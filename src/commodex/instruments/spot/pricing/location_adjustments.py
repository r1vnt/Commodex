"""Per-unit premium or discount for the applicable delivery point."""

from .formula import PriceAdjustment


def location_adjustment(amount, reference):
    return PriceAdjustment("location", amount, reference)
