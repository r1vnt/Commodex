"""Oil-indexed and hybrid energy price formulas, built on the forward pricing layer.

Long-term gas and LNG contracts often price as a slope on an oil average
plus a constant:

    P = slope x average(oil over the indexation window) + constant

The oil average keeps its own quotation (for example USD/bbl). The
contract's indexation rule then restates that number in the gas quotation
(USD/MMBtu): the slope is a pure contractual coefficient, not a physical
energy-equivalence factor. That restatement is recorded as an explicit
:class:`~..pricing.currency.QuotationConversion` with factor 1 naming the
indexation clause, so the arithmetic stays exact and nothing is converted
silently. A currency difference (EUR gas against USD oil) still needs an
agreed FX methodology.

:func:`hybrid_price` mixes complete price rules, for example 60% oil-linked
and 40% hub-indexed. Both builders return ordinary forward price terms that
:func:`~..pricing.resolve_forward_price` resolves, so contracts determine
them like any other formula.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...payoffs.expressions import Add, Constant, ContractParameter, Multiply, Sum
from ...specifications.identifiers import _text
from ...spot.pricing import PriceFixing, formula_price
from ...spot.terms import quotation_expression
from ..exceptions import ForwardValidationError
from ..pricing.averaging import average_price
from ..pricing.currency import QuotationConversion
from ..pricing.formula import bind_sources

__all__ = ["IndexationWindow", "hybrid_price", "oil_indexed_price"]


def _denominator(unit: str) -> str:
    return unit.split("/", 1)[1] if "/" in unit else unit


@dataclass(frozen=True, slots=True)
class IndexationWindow:
    """An ``averaging-lag-reset`` window such as 6-0-1 or 9-0-3.

    ``months(year, month)`` gives the oil months averaged for a delivery
    month. Reset periods of ``reset`` months start in January, so a 9-0-3
    price set for January applies to January-March.
    """

    averaging: int
    lag: int = 0
    reset: int = 1

    def __post_init__(self):
        for name, low in (("averaging", 1), ("lag", 0), ("reset", 1)):
            value = getattr(self, name)
            if type(value) is not int or value < low:
                raise ForwardValidationError(f"Indexation {name} must be a whole number of at least {low}")
        if 12 % self.reset:
            raise ForwardValidationError("The reset period must divide the year evenly")

    @property
    def label(self) -> str:
        return f"{self.averaging}-{self.lag}-{self.reset}"

    def months(self, year: int, month: int) -> tuple[tuple[int, int], ...]:
        if not 1 <= month <= 12:
            raise ForwardValidationError(f"Invalid month {month}")
        reset_start = month - (month - 1) % self.reset
        # Zero-based month indices: the last averaged month precedes the reset start by ``lag`` months.
        last = year * 12 + (reset_start - 1) - 1 - self.lag
        return tuple((index // 12, index % 12 + 1) for index in range(last - self.averaging + 1, last + 1))


def oil_indexed_price(oil_fixings: Sequence[PriceFixing], *, slope, constant=0, indexation_reference: str,
                      oil_currency: str | None = None, oil_quotation_unit: str = "USD/bbl", weights=None,
                      fx_methodology: str | None = None, **quotation):
    """``slope x average(oil_fixings) + constant`` in the contract quotation.

    ``indexation_reference`` names the contract clause that restates the oil
    price in the contract unit. ``fx_methodology`` is required when the oil
    benchmark's currency differs from the contract currency; the FX fixing is
    then supplied at resolution as ``basis_fixings={"oil": fixing}``.
    """
    fixings = tuple(oil_fixings)
    if not fixings:
        raise ForwardValidationError("An oil-indexed price needs at least one oil fixing")
    slope = _exact_decimal(slope, "slope")
    constant = _exact_decimal(constant, "constant")
    if slope <= 0:
        raise ForwardValidationError("An oil-indexation slope must be positive")
    reference = _text(indexation_reference, "indexation reference")
    currency = quotation["currency"]
    unit = quotation_expression(quotation["quotation_unit"], currency)
    oil_currency = oil_currency or currency
    oil_unit = quotation_expression(oil_quotation_unit, oil_currency)
    oil = average_price(fixings, weights=weights, currency=oil_currency, quotation_unit=oil_unit)
    if (oil_currency != currency) != bool(fx_methodology):
        raise ForwardValidationError("Supply an FX methodology exactly when the oil currency differs")
    expression = Add(Multiply(Constant(slope), ContractParameter("oil", unit)), Constant(constant, unit))
    terms = formula_price(expression, currency=currency, quotation_unit=unit,
                          formula_reference=f"oil-indexed {slope} x oil + {constant} ({reference})")
    policy = {"basis_fx": {"oil": fx_methodology},
              "indexation": {"slope": str(slope), "constant": str(constant), "reference": reference}}
    if _denominator(oil_unit) != _denominator(unit):
        restate = QuotationConversion(from_unit=_denominator(oil_unit), to_unit=_denominator(unit), factor=1,
                                      reference=f"oil indexation: {reference}")
        policy["basis_conversion"] = {"oil": restate.to_parameters()}
    return bind_sources(terms, {"oil": oil}, **policy)


def hybrid_price(components: Sequence[tuple[str, object, object]], *, differential=0, conversions=None,
                 fx_methodologies=None, **quotation):
    """A weighted mix of complete price rules: ``sum w_i P_i + differential``.

    ``components`` are ``(name, price_terms, weight)``. Weights are positive
    and sum to one, since a hybrid states each rule's share of the price.
    ``conversions`` and ``fx_methodologies`` map a component name to an
    agreed :class:`QuotationConversion` or FX methodology where its
    quotation differs from the contract's.
    """
    items = tuple(components)
    if len(items) < 2:
        raise ForwardValidationError("A hybrid price mixes at least two price rules")
    names = [_text(name, "component") for name, _, _ in items]
    if len(set(names)) != len(names):
        raise ForwardValidationError("Hybrid components need distinct names")
    weights = [_exact_decimal(weight, "weight") for _, _, weight in items]
    if any(w <= 0 for w in weights) or sum(weights) != Decimal(1):
        raise ForwardValidationError("Hybrid weights must be positive and sum to one")
    conversions = dict(conversions or {})
    fx = dict(fx_methodologies or {})
    if set(conversions) - set(names) or set(fx) - set(names):
        raise ForwardValidationError("Conversions and FX methodologies must name hybrid components")
    currency = quotation["currency"]
    unit = quotation_expression(quotation["quotation_unit"], currency)
    for name, terms, _ in items:
        if (terms.currency != currency) != bool(fx.get(name)):
            raise ForwardValidationError(f"Component {name}: supply an FX methodology exactly when its currency differs")
    nodes = [Multiply(Constant(w), ContractParameter(name, unit)) for name, w in zip(names, weights, strict=True)]
    expression = Sum(*nodes)
    differential = _exact_decimal(differential, "differential")
    if differential:
        expression = Add(expression, Constant(differential, unit))
    terms = formula_price(expression, currency=currency, quotation_unit=unit)
    policy = {"basis_fx": {name: fx.get(name) for name in names},
              "hybrid": {name: str(w) for name, w in zip(names, weights, strict=True)}}
    if conversions:
        for name, conv in conversions.items():
            if not isinstance(conv, QuotationConversion):
                raise ForwardValidationError(f"Component {name}: expected a QuotationConversion")
        policy["basis_conversion"] = {name: conv.to_parameters() for name, conv in conversions.items()}
    return bind_sources(terms, {name: terms_ for name, terms_, _ in items}, **policy)
