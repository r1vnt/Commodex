"""Safe, unit-aware, serialisable declarative payoff expression system (Section 6)."""

from __future__ import annotations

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
from .base import (
    ExpressionCycleError,
    ExpressionError,
    ExpressionEvaluationError,
    ExpressionLimits,
    ExpressionNode,
    ExpressionSecurityError,
    ExpressionSerialisationError,
    ExpressionTypeError,
    ExpressionValidationError,
    coerce_expression,
)
from .builder import ExpressionBuilder, build_expression
from .comparisons import (
    Equal,
    GreaterThan,
    GreaterThanOrEqual,
    LessThan,
    LessThanOrEqual,
    NotEqual,
)
from .compilation import compile_expression
from .conditional import IfElse
from .constants import Constant, constant
from .currency import CurrencyConversion
from .dependency_graph import (
    ExpressionDependencyGraph,
    build_expression_dependency_graph,
    detect_expression_cycles,
    get_expression_dependencies,
)
from .dimensional_inference import infer_expression_dimensions
from .evaluation import evaluate_expression, partially_evaluate_expression
from .fingerprinting import fingerprint_expression
from .functions import (
    DEFAULT_FUNCTION_REGISTRY,
    FunctionRegistry,
    RegisteredFunction,
    RegisteredFunctionSpec,
)
from .logical import And, Not, Or
from .nodes import ALLOWED_NODE_CLASSES, ALLOWED_NODE_TYPES
from .parser import from_declarative_expression, parse_expression
from .path import ObservationCount, PathMaximum, PathMinimum
from .piecewise import Piecewise, PiecewiseCase
from .quantities import QuantityConversion
from .references import ExpressionReference
from .serialisation import (
    deserialise_expression,
    serialise_expression,
    serialise_expression_json,
)
from .simplification import simplify_expression
from .state import StateVariable
from .substitution import (
    inline_references,
    substitute_observations,
    substitute_parameters,
    substitute_state,
    substitute_variables,
)
from .temporal import HistoricalObservation, TerminalObservation
from .type_inference import infer_expression_type
from .types import (
    SCHEMA_VERSION,
    CompiledExpression,
    DimensionInferenceResult,
    ExpressionDependency,
    ExpressionDependencyKind,
    ExpressionEvaluationResult,
    ExpressionEvaluationStatus,
    ExpressionTypeInfo,
    ExpressionValidationIssue,
    ExpressionValidationReport,
    ExpressionValueType,
)
from .validation import validate_expression
from .variables import ContractParameter, ObservableValue, Variable
from .visitors import ExpressionTransformer, ExpressionVisitor
from .walking import (
    expression_depth,
    expression_node_count,
    rebuild_node,
    transform_expression,
    walk_expression,
)

__all__ = (
    # Base, limits & errors
    "SCHEMA_VERSION",
    "ExpressionError",
    "ExpressionSecurityError",
    "ExpressionValidationError",
    "ExpressionCycleError",
    "ExpressionTypeError",
    "ExpressionEvaluationError",
    "ExpressionSerialisationError",
    "ExpressionLimits",
    "ExpressionNode",
    "coerce_expression",
    # Allowlists
    "ALLOWED_NODE_CLASSES",
    "ALLOWED_NODE_TYPES",
    # Types
    "ExpressionValueType",
    "ExpressionEvaluationStatus",
    "ExpressionDependencyKind",
    "ExpressionDependency",
    "ExpressionTypeInfo",
    "DimensionInferenceResult",
    "ExpressionValidationIssue",
    "ExpressionValidationReport",
    "ExpressionEvaluationResult",
    "CompiledExpression",
    "ExpressionDependencyGraph",
    # AST nodes (Section 6.2)
    "Constant",
    "constant",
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
    "RegisteredFunctionSpec",
    "FunctionRegistry",
    "DEFAULT_FUNCTION_REGISTRY",
    "RegisteredFunction",
    # Core API (Section 6.5)
    "ExpressionBuilder",
    "build_expression",
    "parse_expression",
    "from_declarative_expression",
    "validate_expression",
    "infer_expression_type",
    "infer_expression_dimensions",
    "get_expression_dependencies",
    "build_expression_dependency_graph",
    "detect_expression_cycles",
    "substitute_variables",
    "substitute_parameters",
    "substitute_observations",
    "substitute_state",
    "inline_references",
    "evaluate_expression",
    "partially_evaluate_expression",
    "simplify_expression",
    "compile_expression",
    "serialise_expression",
    "serialise_expression_json",
    "deserialise_expression",
    "fingerprint_expression",
    # Visitors & walking
    "ExpressionVisitor",
    "ExpressionTransformer",
    "walk_expression",
    "expression_depth",
    "expression_node_count",
    "rebuild_node",
    "transform_expression",
)
