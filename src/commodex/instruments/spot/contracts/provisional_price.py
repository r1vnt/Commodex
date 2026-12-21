"""Temporary consideration in the same currency and quotation unit as the final terms."""

from dataclasses import replace

from ...cashflows.money import _exact_decimal
from ..exceptions import SpotValidationError
from ..terms import SpotPricingTerms


def provisional_price(provisional_unit_price, *, final_terms: SpotPricingTerms) -> SpotPricingTerms:
    if not isinstance(final_terms, SpotPricingTerms) or final_terms.provisional_pricing:
        raise SpotValidationError("Supply a single final determination rule")
    if not final_terms.currency or not final_terms.quotation_unit:
        raise SpotValidationError("Provisional pricing requires currency and quotation unit")
    return replace(final_terms, provisional_pricing=True, parameters={
        **final_terms.parameters, "provisional_unit_price": _exact_decimal(provisional_unit_price, "provisional price"),
    })
