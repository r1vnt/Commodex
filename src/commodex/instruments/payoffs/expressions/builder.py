"""Fluent ExpressionBuilder and unified build_expression() entry point (Section 6.5)."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.enums import RoundingMode
from ...observables.derived.expression import DeclarativeExpression
from ..primitives.types import BooleanValue, DimensionalValue
from .aggregation import ArithmeticMean, Product, Sum, WeightedMean
from .arithmetic import (
    Absolute,
    Add,
    Divide,
    Maximum,
    Minimum,
    Multiply,
    Negate,
    NegativePart,
    PositivePart,
    Power,
    Round,
    Subtract,
)
from .base import ExpressionLimits, ExpressionNode
from .comparisons import (
    Equal,
    GreaterThan,
    GreaterThanOrEqual,
    LessThan,
    LessThanOrEqual,
    NotEqual,
)
from .conditional import IfElse
from .constants import Constant
from .currency import CurrencyConversion
from .functions import FunctionRegistry, RegisteredFunction
from .logical import And, Not, Or
from .parser import parse_expression
from .path import ObservationCount, PathMaximum, PathMinimum
from .piecewise import Piecewise, PiecewiseCase
from .quantities import QuantityConversion
from .references import ExpressionReference
from .state import StateVariable
from .temporal import HistoricalObservation, TerminalObservation
from .variables import ContractParameter, ObservableValue, Variable

__all__ = (
    "ExpressionBuilder",
    "build_expression",
)


class ExpressionBuilder:
    """Ergonomic static/instance factory for constructing immutable declarative payoff ASTs."""

    @staticmethod
    def const(value: DimensionalValue | BooleanValue | Decimal | int | str | bool, unit: str = "1") -> Constant:
        return Constant(value, unit=unit)

    @staticmethod
    def var(name: str, unit: str | None = None) -> Variable:
        return Variable(name, expected_unit=unit)

    @staticmethod
    def obs(reference: str, unit: str | None = None) -> ObservableValue:
        return ObservableValue(reference, expected_unit=unit)

    @staticmethod
    def param(name: str, unit: str | None = None) -> ContractParameter:
        return ContractParameter(name, expected_unit=unit)

    @staticmethod
    def state(name: str, unit: str | None = None) -> StateVariable:
        return StateVariable(name, expected_unit=unit)

    @staticmethod
    def ref(reference_id: str) -> ExpressionReference:
        return ExpressionReference(reference_id)

    @staticmethod
    def add(left: Any, right: Any) -> Add:
        return Add(left, right)

    @staticmethod
    def sub(left: Any, right: Any) -> Subtract:
        return Subtract(left, right)

    @staticmethod
    def mul(left: Any, right: Any) -> Multiply:
        return Multiply(left, right)

    @staticmethod
    def div(left: Any, right: Any) -> Divide:
        return Divide(left, right)

    @staticmethod
    def pow(base: Any, exponent: Any) -> Power:
        return Power(base, exponent)

    @staticmethod
    def neg(operand: Any) -> Negate:
        return Negate(operand)

    @staticmethod
    def minimum(*operands: Any) -> Minimum:
        return Minimum(*operands)

    @staticmethod
    def maximum(*operands: Any) -> Maximum:
        return Maximum(*operands)

    @staticmethod
    def pos(operand: Any) -> PositivePart:
        return PositivePart(operand)

    @staticmethod
    def neg_part(operand: Any) -> NegativePart:
        return NegativePart(operand)

    @staticmethod
    def abs(operand: Any) -> Absolute:
        return Absolute(operand)

    @staticmethod
    def round(operand: Any, decimals: int, mode: RoundingMode = RoundingMode.HALF_EVEN) -> Round:
        return Round(operand, decimals=decimals, rounding_mode=mode)

    @staticmethod
    def gt(left: Any, right: Any) -> GreaterThan:
        return GreaterThan(left, right)

    @staticmethod
    def ge(left: Any, right: Any) -> GreaterThanOrEqual:
        return GreaterThanOrEqual(left, right)

    @staticmethod
    def lt(left: Any, right: Any) -> LessThan:
        return LessThan(left, right)

    @staticmethod
    def le(left: Any, right: Any) -> LessThanOrEqual:
        return LessThanOrEqual(left, right)

    @staticmethod
    def eq(left: Any, right: Any) -> Equal:
        return Equal(left, right)

    @staticmethod
    def ne(left: Any, right: Any) -> NotEqual:
        return NotEqual(left, right)

    @staticmethod
    def and_(*operands: Any) -> And:
        return And(*operands)

    @staticmethod
    def or_(*operands: Any) -> Or:
        return Or(*operands)

    @staticmethod
    def not_(operand: Any) -> Not:
        return Not(operand)

    @staticmethod
    def if_else(condition: Any, if_true: Any, if_false: Any) -> IfElse:
        return IfElse(condition, if_true, if_false)

    @staticmethod
    def piecewise(cases: tuple[PiecewiseCase, ...], default: Any = None) -> Piecewise:
        return Piecewise(cases=cases, default=default)

    @staticmethod
    def sum(*operands: Any) -> Sum:
        return Sum(*operands)

    @staticmethod
    def product(*operands: Any) -> Product:
        return Product(*operands)

    @staticmethod
    def mean(*operands: Any) -> ArithmeticMean:
        return ArithmeticMean(*operands)

    @staticmethod
    def weighted_mean(values: tuple[Any, ...], weights: tuple[Any, ...]) -> WeightedMean:
        return WeightedMean(values=values, weights=weights)

    @staticmethod
    def terminal(reference: str, observation_date: date | None = None, unit: str | None = None) -> TerminalObservation:
        return TerminalObservation(reference=reference, observation_date=observation_date, expected_unit=unit)

    @staticmethod
    def historical(
        reference: str,
        offset: int = 0,
        observation_date: date | None = None,
        unit: str | None = None,
    ) -> HistoricalObservation:
        return HistoricalObservation(
            reference=reference, offset=offset, observation_date=observation_date, expected_unit=unit
        )

    @staticmethod
    def path_max(reference: str, unit: str | None = None) -> PathMaximum:
        return PathMaximum(reference=reference, expected_unit=unit)

    @staticmethod
    def path_min(reference: str, unit: str | None = None) -> PathMinimum:
        return PathMinimum(reference=reference, expected_unit=unit)

    @staticmethod
    def obs_count(reference: str) -> ObservationCount:
        return ObservationCount(reference=reference)

    @staticmethod
    def convert_unit(operand: Any, target_unit: str) -> QuantityConversion:
        return QuantityConversion(operand, target_unit=target_unit)

    @staticmethod
    def convert_ccy(
        operand: Any,
        target_currency: str,
        *,
        fx_reference: str | None = None,
        fx_rate: Any = None,
    ) -> CurrencyConversion:
        return CurrencyConversion(
            operand,
            target_currency=target_currency,
            fx_reference=fx_reference,
            fx_rate=fx_rate,
        )

    @staticmethod
    def call(name: str, *arguments: Any) -> RegisteredFunction:
        return RegisteredFunction(name, *arguments)


def build_expression(
    spec: ExpressionNode | Mapping[str, Any] | str | DeclarativeExpression,
    *,
    observable_names: Collection[str] = (),
    parameter_names: Collection[str] = (),
    state_names: Collection[str] = (),
    function_registry: FunctionRegistry | None = None,
    limits: ExpressionLimits | None = None,
    validate: bool = True,
) -> ExpressionNode:
    """Build (and optionally validate) a declarative :class:`ExpressionNode` from an AST, dict/JSON, string, or DeclarativeExpression."""
    if isinstance(spec, ExpressionNode):
        node = spec
    elif isinstance(spec, Mapping):
        from .serialisation import deserialise_expression

        node = deserialise_expression(spec, limits=limits)
    elif isinstance(spec, DeclarativeExpression):
        node = parse_expression(
            spec,
            observable_names=observable_names,
            parameter_names=parameter_names,
            state_names=state_names,
            function_registry=function_registry,
            limits=limits,
        )
    elif isinstance(spec, str):
        stripped = spec.strip()
        if stripped.startswith("{"):
            from .serialisation import deserialise_expression

            node = deserialise_expression(stripped, limits=limits)
        else:
            node = parse_expression(
                stripped,
                observable_names=observable_names,
                parameter_names=parameter_names,
                state_names=state_names,
                function_registry=function_registry,
                limits=limits,
            )
    else:
        raise TypeError(f"Unsupported expression specification type: {type(spec).__name__}")

    if validate:
        from .validation import validate_expression

        validate_expression(
            node,
            limits=limits,
            function_registry=function_registry,
            raise_on_error=True,
        )
    return node
