"""Unit-aware mathematical primitives for Commodex payoff evaluation (Section 5)."""

from __future__ import annotations

from .absolute import Absolute, abs_value
from .aggregation import Product, Summation, product, summation
from .arithmetic import (
    Add,
    Divide,
    Multiply,
    Negate,
    Subtract,
    add,
    divide,
    multiply,
    negate,
    subtract,
)
from .clipping import Cap, Clamp, Floor, cap, clamp, floor
from .comparisons import Compare, ComparisonOp, compare, eq, ge, gt, le, lt, ne
from .conditional import Conditional, conditional
from .constants import ONE, ZERO, Constant, constant
from .cumulative import (
    CumulativeMax,
    CumulativeMin,
    CumulativeProduct,
    CumulativeSum,
    cumulative_max,
    cumulative_min,
    cumulative_product,
    cumulative_sum,
)
from .dimensional import (
    align_compatible_pair,
    are_units_compatible,
    convert_dimensional_value,
    divide_dimensional,
    is_dimensionless_unit,
    multiply_dimensional,
    power_dimensional,
    require_dimensionless,
    validate_unit_string,
)
from .exponentials import Exponential, exp
from .extrema import Maximum, Minimum, maximum, minimum
from .indicators import Indicator, indicator
from .logarithms import NaturalLog, ln
from .logical import And, Not, Or, Xor, logical_and, logical_not, logical_or, logical_xor
from .negative_part import NegativePart, negative_part
from .piecewise import Piecewise, PiecewiseBranch, piecewise
from .positive_part import PositivePart, positive_part
from .powers import Power, SquareRoot, power, sqrt
from .rounding import Round, round_value
from .types import (
    BooleanValue,
    DimensionalError,
    DimensionalValue,
    PrimitiveDomainError,
    PrimitiveError,
    PrimitiveEvaluationError,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)
from .validation import PrimitiveValidationIssue, PrimitiveValidationReport, validate_primitive
from .variables import Variable, variable

__all__ = (
    # Core types & errors
    "PrimitiveError",
    "DimensionalError",
    "PrimitiveDomainError",
    "PrimitiveEvaluationError",
    "DimensionalValue",
    "BooleanValue",
    "PrimitiveNode",
    "coerce_dimensional",
    "coerce_node",
    # Dimensional helpers
    "validate_unit_string",
    "is_dimensionless_unit",
    "are_units_compatible",
    "convert_dimensional_value",
    "align_compatible_pair",
    "multiply_dimensional",
    "divide_dimensional",
    "power_dimensional",
    "require_dimensionless",
    # Constants & variables
    "Constant",
    "ZERO",
    "ONE",
    "constant",
    "Variable",
    "variable",
    # Arithmetic
    "Add",
    "Subtract",
    "Multiply",
    "Divide",
    "Negate",
    "add",
    "subtract",
    "multiply",
    "divide",
    "negate",
    # Powers, logarithms, exponentials
    "Power",
    "SquareRoot",
    "power",
    "sqrt",
    "NaturalLog",
    "ln",
    "Exponential",
    "exp",
    # Extrema, parts, absolute
    "Maximum",
    "Minimum",
    "maximum",
    "minimum",
    "PositivePart",
    "positive_part",
    "NegativePart",
    "negative_part",
    "Absolute",
    "abs_value",
    # Comparisons, logic, indicators
    "ComparisonOp",
    "Compare",
    "compare",
    "eq",
    "ne",
    "lt",
    "le",
    "gt",
    "ge",
    "And",
    "Or",
    "Not",
    "Xor",
    "logical_and",
    "logical_or",
    "logical_not",
    "logical_xor",
    "Indicator",
    "indicator",
    # Conditional, piecewise, clipping
    "Conditional",
    "conditional",
    "PiecewiseBranch",
    "Piecewise",
    "piecewise",
    "Cap",
    "Floor",
    "Clamp",
    "cap",
    "floor",
    "clamp",
    # Aggregation & cumulative
    "Summation",
    "Product",
    "summation",
    "product",
    "CumulativeSum",
    "CumulativeProduct",
    "CumulativeMax",
    "CumulativeMin",
    "cumulative_sum",
    "cumulative_product",
    "cumulative_max",
    "cumulative_min",
    # Rounding & validation
    "Round",
    "round_value",
    "PrimitiveValidationIssue",
    "PrimitiveValidationReport",
    "validate_primitive",
)
