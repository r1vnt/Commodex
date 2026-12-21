"""Fixed consideration per quotation unit."""

from ...cashflows.money import _exact_decimal
from ..enums import PriceType
from ..terms import SpotPricingTerms


def fixed_price(price, *, currency: str, quotation_unit: str) -> SpotPricingTerms:
    return SpotPricingTerms(price_type=PriceType.FIXED, fixed_price=_exact_decimal(price, "price"),
                            currency=currency, quotation_unit=quotation_unit)
