"""Signed coefficients and a separate commercial intercept."""

from ...payoffs.expressions import Add, Constant, Multiply, ObservableValue, Sum
from ...spot.pricing import SpotPricingMethod, formula_price, indexed_price
from ...spot.terms import quotation_expression
from ..exceptions import ForwardValidationError

__all__ = ["indexed_price", "multi_index_price"]


def multi_index_price(components, *, differential=0, **terms):
    items = tuple(components)
    if not items:
        raise ForwardValidationError("Supply one or more indices")
    unit = quotation_expression(terms["quotation_unit"], terms["currency"])
    expression = Sum(*(Multiply(Constant(w), ObservableValue(f.name, unit)) for f, w in items))
    if differential:
        expression = Add(expression, Constant(differential, unit))
    return formula_price(expression, fixings=tuple(f for f, _ in items),
                         method=SpotPricingMethod.MULTI_INDEX, **terms)
