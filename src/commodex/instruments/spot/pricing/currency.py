"""Recognised consideration in quotation and optional settlement currencies."""

from ....core.units.currencies import FXFixing
from ...cashflows.money import Money
from ...payoffs.expressions import Constant, Multiply, evaluate_expression
from ...payoffs.primitives.dimensional import DimensionalValue
from ..exceptions import SpotValidationError


def payable_amount(price: DimensionalValue, quantity: DimensionalValue, currency: str) -> Money:
    result = evaluate_expression(Multiply(Constant(price), Constant(quantity)))
    return Money(amount=result.to_unit(currency).value, currency=currency)


def settlement_amount(amount: Money, currency: str, *, fx_fixing: FXFixing | None, as_of):
    if amount.currency == currency:
        return amount
    if fx_fixing is None or fx_fixing.timestamp > as_of:
        return None
    if (fx_fixing.base, fx_fixing.quote) != (amount.currency, currency):
        raise SpotValidationError("Supply an explicit quotation-to-settlement currency fixing")
    return amount.convert(currency, fx_fixing=fx_fixing)
