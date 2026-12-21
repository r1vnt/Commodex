"""A signed contractual difference from a reference commodity or grade."""

from ...payoffs.expressions import Add, Constant, ObservableValue
from ..terms import quotation_expression
from .formula import PriceFixing, SpotPricingMethod, formula_price


def differential_price(reference: PriceFixing, differential, **terms):
    unit = quotation_expression(terms["quotation_unit"], terms["currency"])
    return formula_price(Add(ObservableValue(reference.name, unit), Constant(differential, unit)),
                         fixings=(reference,), method=SpotPricingMethod.DIFFERENTIAL, **terms)
