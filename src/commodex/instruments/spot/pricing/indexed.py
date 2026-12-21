"""Single and multi-index benchmark terms with explicit observation identities."""

from ...payoffs.expressions import Add, Constant, Multiply, ObservableValue, Sum
from ..exceptions import SpotValidationError
from ..terms import quotation_expression
from .formula import PriceFixing, SpotPricingMethod, formula_price


def indexed_price(fixing: PriceFixing, *, multiplier=1, differential=0, **terms):
    unit = quotation_expression(terms["quotation_unit"], terms["currency"])
    expression = Add(Multiply(Constant(multiplier), ObservableValue(fixing.name, unit)), Constant(differential, unit))
    return formula_price(expression, fixings=(fixing,), method=SpotPricingMethod.INDEXED, **terms)


def multi_index_price(components, **terms):
    """Components are (fixing, signed coefficient) pairs in the common quotation unit."""
    items = tuple(components)
    if not items:
        raise SpotValidationError("At least one index is required")
    unit = quotation_expression(terms["quotation_unit"], terms["currency"])
    expression = Sum(*(Multiply(Constant(weight), ObservableValue(f.name, unit)) for f, weight in items))
    return formula_price(expression, fixings=tuple(f for f, _ in items), method=SpotPricingMethod.MULTI_INDEX, **terms)
