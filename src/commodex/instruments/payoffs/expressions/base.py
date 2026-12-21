"""Abstract base node, security/structural limits, and error hierarchy for declarative payoff expressions (Section 6)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..exceptions import PayoffExpressionError, InvalidExpressionError, PayoffSerialisationError
from ..primitives.types import BooleanValue, DimensionalValue, PrimitiveError

__all__ = (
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
)


class ExpressionError(PayoffExpressionError, PrimitiveError):
    """Base error for declarative payoff expressions."""


class ExpressionSecurityError(ExpressionError):
    """Raised when an expression violates security allowlists or complexity limits."""


class ExpressionValidationError(InvalidExpressionError, ExpressionError):
    """Raised when an expression fails structural, type, dimensional, or domain validation."""


class ExpressionCycleError(ExpressionValidationError):
    """Raised when cyclic expression references are detected."""


class ExpressionTypeError(ExpressionValidationError):
    """Raised when an expression violates static or runtime type safety."""


class ExpressionEvaluationError(ExpressionError):
    """Raised when an expression cannot be evaluated (e.g. unresolved dependency)."""


class ExpressionSerialisationError(PayoffSerialisationError, ExpressionError):
    """Raised when an expression payload cannot be safely serialised or deserialised."""


@dataclass(frozen=True, slots=True)
class ExpressionLimits:
    """Explicit safety ceilings enforced during parsing, validation, deserialisation, and evaluation."""

    max_depth: int = 64
    max_nodes: int = 2048
    max_arity: int = 256

    def __post_init__(self) -> None:
        for field_name in ("max_depth", "max_nodes", "max_arity"):
            val = getattr(self, field_name)
            if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                raise ValueError(f"ExpressionLimits.{field_name} must be a positive int")


def coerce_expression(
    value: ExpressionNode | DimensionalValue | BooleanValue | Decimal | int | str | bool,
    *,
    unit: str = "1",
) -> ExpressionNode:
    """Coerce raw literal values into :class:`Constant` nodes so AST composition stays ergonomic."""
    if isinstance(value, ExpressionNode):
        return value
    from .constants import Constant

    if isinstance(value, (DimensionalValue, BooleanValue, bool)):
        return Constant(value)
    return Constant(value, unit=unit)


class ExpressionNode(ABC):
    """Immutable declarative AST node for safe, unit-aware commodity payoff expressions."""

    node_type: ClassVar[str]

    @abstractmethod
    def children(self) -> tuple[ExpressionNode, ...]:
        """Return direct child :class:`ExpressionNode` instances in deterministic order."""

    @abstractmethod
    def to_symbolic(self) -> str:
        """Return a deterministic human-readable representation."""

    @abstractmethod
    def to_dict(self) -> dict[str, Any]:
        """Return the canonical JSON-serialisable dictionary for this node."""

    def fingerprint(self) -> str:
        """Deterministic SHA-256 fingerprint of this declarative expression."""
        from .fingerprinting import fingerprint_expression

        return fingerprint_expression(self)

    def evaluate(self, context: Any = None, **kwargs: Any) -> DimensionalValue | BooleanValue:
        """Evaluate this expression deterministically via :func:`evaluate_expression`."""
        from .evaluation import evaluate_expression

        return evaluate_expression(self, context, **kwargs)

    # Ergonomic operator overloads for building declarative payoff trees
    def __add__(self, other: Any) -> ExpressionNode:
        from .arithmetic import Add

        return Add(self, coerce_expression(other))

    def __radd__(self, other: Any) -> ExpressionNode:
        from .arithmetic import Add

        return Add(coerce_expression(other), self)

    def __sub__(self, other: Any) -> ExpressionNode:
        from .arithmetic import Subtract

        return Subtract(self, coerce_expression(other))

    def __rsub__(self, other: Any) -> ExpressionNode:
        from .arithmetic import Subtract

        return Subtract(coerce_expression(other), self)

    def __mul__(self, other: Any) -> ExpressionNode:
        from .arithmetic import Multiply

        return Multiply(self, coerce_expression(other))

    def __rmul__(self, other: Any) -> ExpressionNode:
        from .arithmetic import Multiply

        return Multiply(coerce_expression(other), self)

    def __truediv__(self, other: Any) -> ExpressionNode:
        from .arithmetic import Divide

        return Divide(self, coerce_expression(other))

    def __rtruediv__(self, other: Any) -> ExpressionNode:
        from .arithmetic import Divide

        return Divide(coerce_expression(other), self)

    def __pow__(self, other: Any) -> ExpressionNode:
        from .arithmetic import Power

        return Power(self, coerce_expression(other))

    def __neg__(self) -> ExpressionNode:
        from .arithmetic import Negate

        return Negate(self)
