"""Quantity-dependent whole-lot price bands with inclusive lower endpoints."""

from ...cashflows.money import _exact_decimal
from ...payoffs.expressions import Constant, ContractParameter, GreaterThanOrEqual, IfElse
from ..exceptions import SpotValidationError
from ..terms import quotation_expression
from .formula import PriceAdjustment, SpotPricingMethod, formula_price


def quantity_adjustment(amount, reference):
    return PriceAdjustment("quantity", amount, reference)


def tiered_price(bands, *, quantity_unit, **terms):
    items = tuple((_exact_decimal(start), price) for start, price in bands)
    if not items or items[0][0] != 0 or any(a[0] >= b[0] for a, b in zip(items, items[1:])):
        raise SpotValidationError("Tier thresholds must start at zero and strictly increase")
    quantity = ContractParameter("payable_quantity", quantity_unit)
    unit = quotation_expression(terms["quotation_unit"], terms["currency"])
    result = Constant(items[0][1], unit)
    for minimum, price in items[1:]:
        result = IfElse(GreaterThanOrEqual(quantity, Constant(minimum, quantity_unit)),
                        Constant(price, unit), result)
    return formula_price(result, method=SpotPricingMethod.TIERED, **terms)
