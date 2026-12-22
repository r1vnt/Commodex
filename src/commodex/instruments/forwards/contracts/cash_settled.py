"""Bind an independent reference price to a financial forward."""

from ...spot.pricing import PriceFixing, indexed_price
from ..exceptions import ForwardValidationError
from .outright import ForwardContract


def cash_settled(instrument, *, reference, **terms):
    if instrument.settlement_terms.settlement_method not in ("cash", "non_deliverable"):
        raise ForwardValidationError("Expected financial settlement terms")
    if isinstance(reference, PriceFixing):
        price = instrument.pricing_terms
        reference = indexed_price(reference, currency=price.currency, quotation_unit=price.quotation_unit)
    return ForwardContract(instrument=instrument, settlement_reference=reference, **terms)
