"""Central catalogue and security allowlist of all permitted payoff expression node types (Section 6.2 & 6.6)."""

from __future__ import annotations

from types import MappingProxyType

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
from .base import ExpressionNode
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
from .functions import RegisteredFunction
from .logical import And, Not, Or
from .path import ObservationCount, PathMaximum, PathMinimum
from .piecewise import Piecewise, PiecewiseCase
from .quantities import QuantityConversion
from .references import ExpressionReference
from .state import StateVariable
from .temporal import HistoricalObservation, TerminalObservation
from .variables import ContractParameter, ObservableValue, Variable

_ALL_NODE_CLASSES: tuple[type[ExpressionNode], ...] = (
    Constant,
    Variable,
    ObservableValue,
    ContractParameter,
    StateVariable,
    ExpressionReference,
    Add,
    Subtract,
    Multiply,
    Divide,
    Power,
    Negate,
    Minimum,
    Maximum,
    PositivePart,
    NegativePart,
    Absolute,
    Round,
    GreaterThan,
    GreaterThanOrEqual,
    LessThan,
    LessThanOrEqual,
    Equal,
    NotEqual,
    And,
    Or,
    Not,
    IfElse,
    Piecewise,
    Sum,
    Product,
    ArithmeticMean,
    WeightedMean,
    TerminalObservation,
    HistoricalObservation,
    PathMaximum,
    PathMinimum,
    ObservationCount,
    QuantityConversion,
    CurrencyConversion,
    RegisteredFunction,
)

ALLOWED_NODE_CLASSES: frozenset[type[ExpressionNode]] = frozenset(_ALL_NODE_CLASSES)
ALLOWED_NODE_TYPES: MappingProxyType[str, type[ExpressionNode]] = MappingProxyType(
    {cls.node_type: cls for cls in _ALL_NODE_CLASSES}
)

__all__ = (
    "ALLOWED_NODE_CLASSES",
    "ALLOWED_NODE_TYPES",
    "Constant",
    "Variable",
    "ObservableValue",
    "ContractParameter",
    "StateVariable",
    "ExpressionReference",
    "Add",
    "Subtract",
    "Multiply",
    "Divide",
    "Power",
    "Negate",
    "Minimum",
    "Maximum",
    "PositivePart",
    "NegativePart",
    "Absolute",
    "Round",
    "GreaterThan",
    "GreaterThanOrEqual",
    "LessThan",
    "LessThanOrEqual",
    "Equal",
    "NotEqual",
    "And",
    "Or",
    "Not",
    "IfElse",
    "PiecewiseCase",
    "Piecewise",
    "Sum",
    "Product",
    "ArithmeticMean",
    "WeightedMean",
    "TerminalObservation",
    "HistoricalObservation",
    "PathMaximum",
    "PathMinimum",
    "ObservationCount",
    "QuantityConversion",
    "CurrencyConversion",
    "RegisteredFunction",
)
