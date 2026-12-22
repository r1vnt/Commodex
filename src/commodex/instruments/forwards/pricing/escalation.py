"""Escalation is fixed against a contractual period, independently of evaluation time."""

from dataclasses import replace
from datetime import date
from itertools import pairwise

from ...cashflows.money import _exact_decimal
from ...payoffs.expressions import (
    Add,
    Constant,
    ContractParameter,
    Divide,
    ExpressionNode,
    GreaterThanOrEqual,
    IfElse,
    Maximum,
    Minimum,
    Multiply,
    ObservableValue,
    Power,
    Subtract,
)
from ...spot.pricing import PriceFixing, formula_price
from ...spot.terms import quotation_expression
from ..exceptions import ForwardValidationError


def time_tiered_price(bands, *, pricing_date: date):
    """Select the last inclusive effective date. Each tier carries a complete price rule."""
    tiers = tuple(bands)
    if type(pricing_date) is not date or not tiers or any(type(day) is not date for day, _ in tiers):
        raise ForwardValidationError("Supply dated pricing tiers")
    if any(a[0] >= b[0] for a, b in pairwise(tiers)):
        raise ForwardValidationError("Pricing dates must increase strictly")
    for day, terms in reversed(tiers):
        if day <= pricing_date:
            return replace(terms, parameters={**terms.parameters, "effective_from": day.isoformat(),
                                               "pricing_date": pricing_date.isoformat()})
    raise ForwardValidationError("No price effective for this period")


def escalating_price(base_price, *, annual_rate=None, years=None, factors=(), threshold=None,
                     factor_expression=None, fixings=(), factor_cap=None, factor_floor=None, **terms):
    """Compound whole annual steps and apply weighted index changes to the base.

    Each factor is (current, base, participation). Named inputs are dimensionless
    contractual parameters. Dated PriceFixings use the contract quotation.
    An explicit factor expression replaces the standard factor construction.
    Threshold is the minimum fractional increase that activates the adjustment.
    ``factor_cap`` and ``factor_floor`` bound the escalation factor itself (for
    example 1.05 limits the increase to five percent); ``cap_price`` and
    ``floor_price`` bound the resulting price.
    """
    unit = quotation_expression(terms["quotation_unit"], terms["currency"])
    bindings = {f.name: f for f in fixings}
    factors = tuple(factors)

    def node(value):
        if isinstance(value, PriceFixing):
            if bindings.setdefault(value.name, value) != value:
                raise ForwardValidationError("Conflicting escalation inputs")
            return ObservableValue(value.name, unit)
        if isinstance(value, str):
            return ContractParameter(value, "1")
        return Constant(_exact_decimal(value))

    one = Constant(1)
    if factor_expression is not None:
        if factors or annual_rate is not None or years is not None or not isinstance(factor_expression, ExpressionNode):
            raise ForwardValidationError("Supply one explicit escalation formula")
        factor = factor_expression
    else:
        if (annual_rate is None) != (years is None) or (not factors and annual_rate is None):
            raise ForwardValidationError("Specify index factors or an annual rate and step count")
        factor = one
        for current, base, participation in factors:
            change = Subtract(Divide(node(current), node(base)), one)
            factor = Add(factor, Multiply(Constant(participation), change))
        if annual_rate is not None:
            if type(years) is not int or years < 0:
                raise ForwardValidationError("Expected a non-negative whole number of annual steps")
            factor = Multiply(factor, Power(Add(one, Constant(annual_rate)), Constant(years)))
    if threshold is not None:
        factor = IfElse(GreaterThanOrEqual(factor, Add(one, Constant(threshold))), factor, one)
    bounds = [None if b is None else _exact_decimal(b, name)
              for b, name in ((factor_floor, "factor_floor"), (factor_cap, "factor_cap"))]
    if any(b is not None and b <= 0 for b in bounds) or (None not in bounds and bounds[0] > bounds[1]):
        raise ForwardValidationError("Escalation factor bounds must be positive with floor <= cap")
    if bounds[0] is not None:
        factor = Maximum(factor, Constant(bounds[0]))
    if bounds[1] is not None:
        factor = Minimum(factor, Constant(bounds[1]))
    return formula_price(Multiply(Constant(base_price, unit), factor), fixings=tuple(bindings.values()), **terms)
