"""Externally fixed consideration. No market data is fetched here."""

from ...cashflows.money import _exact_decimal
from ..enums import PriceType
from ..exceptions import SpotValidationError
from ..references import BenchmarkReference
from ..terms import SpotPricingTerms


def floating_price(benchmark: BenchmarkReference, *, currency: str, quotation_unit: str,
                   differential=None, averaging_convention_id=None) -> SpotPricingTerms:
    if not isinstance(benchmark, BenchmarkReference):
        raise SpotValidationError("Floating pricing requires a benchmark or fixing reference")
    return SpotPricingTerms(
        price_type=PriceType.FLOATING, benchmark_reference=benchmark, currency=currency,
        quotation_unit=quotation_unit, averaging_convention_id=averaging_convention_id,
        differential=None if differential is None else _exact_decimal(differential, "differential"),
    )
