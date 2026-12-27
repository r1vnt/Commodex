"""Formula legs: several references, each with its own weight, conversion and lag.

P = multiplier x (constant + sum(weight_i x conversion_i x observed_i)) + differential.

Each component observes its benchmark over its own window: the period
itself, the period shifted back ``lag_months``, or a lagged average of
``window_months`` whole months ending ``lag_months`` before the period (an
oil-linked gas price averaging Brent over the six months ending three months
earlier is ``lag_months=3, window_months=6``; add ``hold_months`` for the
6-1-3 form, see :mod:`..pricing.lagged`). A conversion other than 1 must say
where it comes from, because a factor such as barrels to MMBtu is a
contractual choice, not a constant.

A component may also floor and cap its reference price and change slope at
price thresholds (:mod:`..pricing.formulas`); the whole formula is evaluated
by the shared expression engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ....core.conventions.settlement.averaging import AveragingMethod
from ..enums import AmountStatus, LegKind
from ..exceptions import InvalidSwapPriceRuleError
from ..pricing.formulas import SlopeBand, TermShape, check_weight_total, evaluate_terms
from ..references import BenchmarkReference
from ..types import LegPriceRule, lagged_window
from .base import (
    LegInputs,
    LegPeriodAmount,
    _exact,
    apply_price_features,
    combine_status,
    finish,
    observe,
    period_quantity,
)

__all__ = ["FormulaComponent", "FormulaDefinition", "evaluate_formula", "formula_rule"]


def _number(value, name: str) -> Decimal:
    try:
        return _exact(value, name)
    except ValueError as exc:
        raise InvalidSwapPriceRuleError(str(exc)) from exc


@dataclass(frozen=True, slots=True, kw_only=True)
class FormulaComponent:
    """One reference in a formula."""

    benchmark: BenchmarkReference
    weight: Decimal = Decimal(1)
    conversion_factor: Decimal = Decimal(1)
    conversion_basis: str | None = None  # where a factor other than 1 comes from
    lag_months: int = 0
    window_months: int | None = None
    hold_months: int | None = None
    hold_anchor_month: int = 1
    averaging: AveragingMethod | None = None
    slope: Decimal = Decimal(1)  # below the first band
    bands: tuple[SlopeBand, ...] = ()  # slope changes at price thresholds
    floor: Decimal | None = None  # on the observed reference price, in its own units
    cap: Decimal | None = None

    def __post_init__(self):
        if not isinstance(self.benchmark, BenchmarkReference):
            raise InvalidSwapPriceRuleError("A formula component refers to a BenchmarkReference")
        object.__setattr__(self, "weight", _number(self.weight, "weight"))
        object.__setattr__(self, "conversion_factor", _number(self.conversion_factor, "conversion_factor"))
        if self.weight == 0:
            raise InvalidSwapPriceRuleError("A zero weight: leave the component out instead")
        if self.conversion_factor <= 0:
            raise InvalidSwapPriceRuleError("A conversion factor is positive")
        if self.conversion_factor != 1 and not self.conversion_basis:
            raise InvalidSwapPriceRuleError(f"State the basis of the {self.benchmark.benchmark_id} conversion "
                                            f"factor {self.conversion_factor}")
        for name, minimum in (("lag_months", 0), ("window_months", 1), ("hold_months", 1), ("hold_anchor_month", 1)):
            value = getattr(self, name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < minimum):
                raise InvalidSwapPriceRuleError(f"{name} must be an int >= {minimum}")
        if self.averaging is not None:
            object.__setattr__(self, "averaging", AveragingMethod(self.averaging))
        if self.window_months is not None and self.averaging is None:
            raise InvalidSwapPriceRuleError("A lagged window is averaged; state the averaging method")
        if self.hold_months is not None and self.window_months is None:
            raise InvalidSwapPriceRuleError("A hold period applies to a lagged average; state window_months")
        object.__setattr__(self, "shape", TermShape(weight=self.weight, conversion_factor=self.conversion_factor,
                                                    slope=self.slope, bands=self.bands, floor=self.floor,
                                                    cap=self.cap))
        for name in ("slope", "bands", "floor", "cap"):
            object.__setattr__(self, name, getattr(self.shape, name))

    shape: TermShape = field(default=None, init=False, repr=False)  # derived from the fields above

    @property
    def key(self) -> tuple:
        return (self.benchmark.benchmark_id, self.lag_months, self.window_months, self.hold_months, self.averaging)

    def window(self, accrual_start: date, accrual_end: date) -> tuple[date, date]:
        return lagged_window(accrual_start, accrual_end, self.lag_months, self.window_months, self.hold_months,
                             self.hold_anchor_month)


@dataclass(frozen=True, slots=True, kw_only=True)
class FormulaDefinition:
    """A contractual price formula: a constant plus weighted, converted, lagged references."""

    formula_id: str
    components: tuple[FormulaComponent, ...]
    constant: Decimal = Decimal(0)
    weight_total: Decimal | None = None  # what the component weights must add up to, if the contract says
    description: str | None = None

    def __post_init__(self):
        if not isinstance(self.formula_id, str) or not self.formula_id.strip():
            raise InvalidSwapPriceRuleError("A formula has an id")
        object.__setattr__(self, "components", tuple(self.components))
        if not self.components or not all(isinstance(c, FormulaComponent) for c in self.components):
            raise InvalidSwapPriceRuleError("A formula has at least one FormulaComponent")
        if len({c.key for c in self.components}) != len(self.components):
            raise InvalidSwapPriceRuleError("Two identical components: combine their weights")
        object.__setattr__(self, "constant", _number(self.constant, "constant"))
        if self.weight_total is not None:
            object.__setattr__(self, "weight_total", _number(self.weight_total, "weight_total"))
        check_weight_total([c.weight for c in self.components], self.weight_total)


def formula_rule(*, currency: str, formula: FormulaDefinition, unit: str | None = None, multiplier=1,
                 differential=0) -> LegPriceRule:
    """A formula price rule."""
    return LegPriceRule(kind=LegKind.FORMULA, price_currency=currency, price_unit=unit, formula=formula,
                        multiplier=multiplier, differential=differential)


def evaluate_formula(leg, period, inputs: LegInputs, *, fx=None) -> LegPeriodAmount:
    rule = leg.price_rule
    formula: FormulaDefinition = rule.formula
    observations = [observe(c.benchmark.benchmark_id, *c.window(period.accrual_start, period.accrual_end), inputs,
                            averaging=c.averaging, rounding=leg.rounding) for c in formula.components]
    status = combine_status(o.status for o in observations)
    missing = [k for o in observations for k in o.requirement_keys]
    price, expression = None, None
    if status is not AmountStatus.UNRESOLVED:
        result = evaluate_terms([c.shape for c in formula.components], [o.value for o in observations],
                                constant=formula.constant)
        expression = result.expression
        price = leg.rounding.round_price(rule.multiplier * result.value + rule.differential)
        price, featured = apply_price_features(leg, price, inputs)
    else:
        featured = {}
    quantity, quantity_missing = period_quantity(leg, period, inputs)
    if quantity is None:
        status = AmountStatus.UNRESOLVED
    return finish(leg, period, price=price, quantity=quantity,
                  price_amount=price * quantity if price is not None and quantity is not None else None,
                  status=status, inputs=inputs, fx=fx, observations=observations,
                  missing=[*missing, *quantity_missing],
                  components={"formula_id": formula.formula_id, "constant": formula.constant,
                              "multiplier": rule.multiplier, "differential": rule.differential,
                              "expression": expression, **featured})
