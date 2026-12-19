"""Declarative comparison expression nodes returning boolean values (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from .base import ExpressionNode, coerce_expression

__all__ = (
    "GreaterThan",
    "GreaterThanOrEqual",
    "LessThan",
    "LessThanOrEqual",
    "Equal",
    "NotEqual",
)


@dataclass(frozen=True, slots=True)
class GreaterThan(ExpressionNode):
    """Strict comparison ``left > right``."""

    node_type: ClassVar[str] = "greater_than"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} > {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}


@dataclass(frozen=True, slots=True)
class GreaterThanOrEqual(ExpressionNode):
    """Comparison ``left >= right``."""

    node_type: ClassVar[str] = "greater_than_or_equal"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} >= {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}


@dataclass(frozen=True, slots=True)
class LessThan(ExpressionNode):
    """Strict comparison ``left < right``."""

    node_type: ClassVar[str] = "less_than"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} < {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}


@dataclass(frozen=True, slots=True)
class LessThanOrEqual(ExpressionNode):
    """Comparison ``left <= right``."""

    node_type: ClassVar[str] = "less_than_or_equal"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} <= {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}


@dataclass(frozen=True, slots=True)
class Equal(ExpressionNode):
    """Equality comparison ``left == right``."""

    node_type: ClassVar[str] = "equal"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} == {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}


@dataclass(frozen=True, slots=True)
class NotEqual(ExpressionNode):
    """Inequality comparison ``left != right``."""

    node_type: ClassVar[str] = "not_equal"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} != {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}
