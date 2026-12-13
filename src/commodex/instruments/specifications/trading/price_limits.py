"""The product's resolved quotation supplies its executable price grid."""

from ..quotation import PriceBoundsSpecification, QuotationSpecification, TickPurpose, get_tick_size


def validate_price_context(context):
    if context is not None and context.purpose == TickPurpose.SETTLEMENT:
        raise ValueError("Settlement precision cannot be used for trading")


def price_increment(quotation: QuotationSpecification, price=None, *, context=None):
    if not isinstance(quotation, QuotationSpecification):
        raise TypeError("Expected the resolved product quotation")
    validate_price_context(context)
    return get_tick_size(quotation.tick_size, price, context=context)
