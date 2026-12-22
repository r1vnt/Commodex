"""A basis can compare individual fixings or independently determined price formulas.

Both legs are restated in the contract's currency and quotation unit before
they are subtracted: an FX methodology for a foreign-currency leg, and an
agreed :class:`~.currency.QuotationConversion` for a leg quoted per a
different physical unit (for example $/t against $/bbl).
"""

from ...payoffs.expressions import ContractParameter, Subtract
from ...spot.pricing import PriceFixing, formula_price
from ...spot.terms import quotation_expression
from ..exceptions import ForwardValidationError
from .currency import QuotationConversion
from .formula import bind_sources
from .indexed import indexed_price, multi_index_price


def basis_price(receive, pay, *, receive_fx=None, pay_fx=None, receive_conversion=None, pay_conversion=None,
                **quotation):
    """FX arguments name agreed methodologies. Supply fixings keyed by receive/pay.

    A fixing leg quoted in another unit or currency is first given its own
    quotation (``indexed_price``) so the conversion applies to it.
    """
    conversions = {"receive": receive_conversion, "pay": pay_conversion}
    for name, conv in conversions.items():
        if conv is not None and not isinstance(conv, QuotationConversion):
            raise ForwardValidationError(f"{name}_conversion must be a QuotationConversion")
    if isinstance(receive, PriceFixing) and isinstance(pay, PriceFixing):
        if (receive.reference, receive.key) == (pay.reference, pay.key):
            raise ForwardValidationError("Supply two distinct reference occurrences")
        if not receive_fx and not pay_fx and not any(conversions.values()):
            return multi_index_price(((receive, 1), (pay, -1)), **quotation)
    unit = quotation_expression(quotation["quotation_unit"], quotation["currency"])
    sources = {}
    methods = {}
    for name, source, method in (("receive", receive, receive_fx), ("pay", pay, pay_fx)):
        if isinstance(source, PriceFixing):
            source = indexed_price(source, currency=quotation["currency"], quotation_unit=unit)
        if (source.currency != quotation["currency"]) != bool(method):
            raise ForwardValidationError("Specify a conversion rule for each foreign basis leg only")
        sources[name] = source
        methods[name] = method
    expr = Subtract(ContractParameter("receive", unit), ContractParameter("pay", unit))
    policy = {"basis_fx": methods}
    agreed = {name: conv.to_parameters() for name, conv in conversions.items() if conv is not None}
    if agreed:
        policy["basis_conversion"] = agreed
    return bind_sources(formula_price(expr, **quotation), sources, **policy)
