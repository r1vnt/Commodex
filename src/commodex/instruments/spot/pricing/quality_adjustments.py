"""Commercial quality terms, supplied following grade determination."""

from .formula import PriceAdjustment


def quality_adjustment(amount, reference):
    return PriceAdjustment("quality", amount, reference)
