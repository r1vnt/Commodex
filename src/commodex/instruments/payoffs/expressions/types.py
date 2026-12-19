"""Shared immutable data structures for declarative payoff expressions (Section 6)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..primitives.types import BooleanValue, DimensionalValue
from .base import ExpressionLimits, ExpressionNode

__all__ = (
    "SCHEMA_VERSION",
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
)

SCHEMA_VERSION = "1.0.0"


class ExpressionValueType(StrEnum):
    """Static value domain inferred for an expression node."""

    NUMERIC = "numeric"
    BOOLEAN = "boolean"
    SERIES = "series"
    UNKNOWN = "unknown"


class ExpressionEvaluationStatus(StrEnum):
    """Outcome classification of a full or partial expression evaluation."""

    EVALUATED = "evaluated"
    PARTIAL = "partial"
    UNRESOLVED = "unresolved"


class ExpressionDependencyKind(StrEnum):
    """Kind of external dependency referenced by an expression."""

    OBSERVABLE = "observable"
    PARAMETER = "parameter"
    STATE = "state"
    VARIABLE = "variable"
    REFERENCE = "reference"
    FUNCTION = "function"
    FX = "fx"


@dataclass(frozen=True, slots=True)
class ExpressionDependency:
    """Explicit external dependency extracted from an expression AST."""

    kind: ExpressionDependencyKind
    name: str
    expected_unit: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class ExpressionTypeInfo:
    """Result of static type inference over an expression AST."""

    value_type: ExpressionValueType
    is_constant: bool = False


@dataclass(frozen=True, slots=True)
class DimensionInferenceResult:
    """Result of static unit / dimensional inference over an expression AST."""

    unit: str | None
    is_dimensionless: bool | None
    is_compatible: bool
    issues: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ExpressionValidationIssue:
    """Single validation finding reported by :func:`validate_expression`."""

    code: str
    message: str
    node_type: str | None = None
    symbolic: str | None = None


@dataclass(frozen=True, slots=True)
class ExpressionValidationReport:
    """Immutable validation summary for a declarative payoff expression."""

    is_valid: bool
    issues: tuple[ExpressionValidationIssue, ...] = ()
    depth: int = 0
    node_count: int = 0
    inferred_type: ExpressionValueType = ExpressionValueType.UNKNOWN
    inferred_unit: str | None = None
    dependencies: tuple[ExpressionDependency, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


@dataclass(frozen=True, slots=True)
class ExpressionEvaluationResult:
    """Result of evaluating or partially evaluating a declarative payoff expression."""

    status: ExpressionEvaluationStatus
    value: DimensionalValue | BooleanValue | None = None
    residual: ExpressionNode | None = None
    resolved_dependencies: tuple[ExpressionDependency, ...] = ()
    unresolved_dependencies: tuple[ExpressionDependency, ...] = ()
    rounding_stages_applied: int = 0


@dataclass(frozen=True, slots=True)
class CompiledExpression:
    """Pre-validated, fingerprinted, ready-to-evaluate compiled payoff expression."""

    expression: ExpressionNode
    fingerprint: str
    inferred_type: ExpressionValueType
    inferred_unit: str | None
    dependencies: tuple[ExpressionDependency, ...]
    limits: ExpressionLimits
    _evaluator: Callable[..., DimensionalValue | BooleanValue] = field(repr=False, compare=False)
    _partial_evaluator: Callable[..., ExpressionEvaluationResult] = field(repr=False, compare=False)

    def evaluate(self, context: Any = None, **kwargs: Any) -> DimensionalValue | BooleanValue:
        """Evaluate this compiled expression deterministically."""
        return self._evaluator(context, **kwargs)

    def partially_evaluate(self, context: Any = None, **kwargs: Any) -> ExpressionEvaluationResult:
        """Partially evaluate this compiled expression without coercing missing inputs to zero."""
        return self._partial_evaluator(context, **kwargs)
