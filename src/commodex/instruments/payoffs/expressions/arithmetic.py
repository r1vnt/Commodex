"""Declarative arithmetic, extrema, part, absolute, and contractual rounding expression nodes (Section 6.2 & 6.6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ....core.conventions.enums import RoundingMode
from ..primitives.types import PrimitiveDomainError
from .base import ExpressionNode, coerce_expression

__all__ = (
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
)


def _unpack_variadic(args: tuple[Any, ...], name: str) -> tuple[ExpressionNode, ...]:
    if len(args) == 1 and isinstance(args[0], (tuple, list)):
        items = tuple(coerce_expression(x) for x in args[0])
    else:
        items = tuple(coerce_expression(x) for x in args)
    if not items:
        raise PrimitiveDomainError(f"{name} requires at least one operand")
    return items


@dataclass(frozen=True, slots=True)
class Add(ExpressionNode):
    """Binary addition node ``left + right``."""

    node_type: ClassVar[str] = "add"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} + {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}


@dataclass(frozen=True, slots=True)
class Subtract(ExpressionNode):
    """Binary subtraction node ``left - right``."""

    node_type: ClassVar[str] = "subtract"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} - {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}


@dataclass(frozen=True, slots=True)
class Multiply(ExpressionNode):
    """Binary multiplication node ``left * right``."""

    node_type: ClassVar[str] = "multiply"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} * {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}


@dataclass(frozen=True, slots=True)
class Divide(ExpressionNode):
    """Binary division node ``left / right``."""

    node_type: ClassVar[str] = "divide"
    left: ExpressionNode
    right: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_expression(self.left))
        object.__setattr__(self, "right", coerce_expression(self.right))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.left, self.right)

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} / {self.right.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [self.left.to_dict(), self.right.to_dict()]}


@dataclass(frozen=True, slots=True)
class Power(ExpressionNode):
    """Exponentiation node ``base ^ exponent``."""

    node_type: ClassVar[str] = "power"
    base: ExpressionNode
    exponent: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "base", coerce_expression(self.base))
        object.__setattr__(self, "exponent", coerce_expression(self.exponent))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.base, self.exponent)

    def to_symbolic(self) -> str:
        return f"({self.base.to_symbolic()} ^ {self.exponent.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "base": self.base.to_dict(), "exponent": self.exponent.to_dict()}


@dataclass(frozen=True, slots=True)
class Negate(ExpressionNode):
    """Unary negation node ``-operand``."""

    node_type: ClassVar[str] = "negate"
    operand: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_expression(self.operand))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.operand,)

    def to_symbolic(self) -> str:
        return f"(-{self.operand.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operand": self.operand.to_dict()}


@dataclass(frozen=True, slots=True, init=False)
class Minimum(ExpressionNode):
    """Minimum across one or more operands ``min(x_1, ..., x_n)``."""

    node_type: ClassVar[str] = "minimum"
    operands: tuple[ExpressionNode, ...]

    def __init__(self, *operands: Any) -> None:
        object.__setattr__(self, "operands", _unpack_variadic(operands, "Minimum"))

    def children(self) -> tuple[ExpressionNode, ...]:
        return self.operands

    def to_symbolic(self) -> str:
        return f"min({', '.join(op.to_symbolic() for op in self.operands)})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [op.to_dict() for op in self.operands]}


@dataclass(frozen=True, slots=True, init=False)
class Maximum(ExpressionNode):
    """Maximum across one or more operands ``max(x_1, ..., x_n)``."""

    node_type: ClassVar[str] = "maximum"
    operands: tuple[ExpressionNode, ...]

    def __init__(self, *operands: Any) -> None:
        object.__setattr__(self, "operands", _unpack_variadic(operands, "Maximum"))

    def children(self) -> tuple[ExpressionNode, ...]:
        return self.operands

    def to_symbolic(self) -> str:
        return f"max({', '.join(op.to_symbolic() for op in self.operands)})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [op.to_dict() for op in self.operands]}


@dataclass(frozen=True, slots=True)
class PositivePart(ExpressionNode):
    """Positive part ``max(operand, 0)`` preserving units."""

    node_type: ClassVar[str] = "positive_part"
    operand: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_expression(self.operand))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.operand,)

    def to_symbolic(self) -> str:
        return f"max({self.operand.to_symbolic()}, 0)"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operand": self.operand.to_dict()}


@dataclass(frozen=True, slots=True)
class NegativePart(ExpressionNode):
    """Negative part magnitude ``max(-operand, 0)`` preserving units."""

    node_type: ClassVar[str] = "negative_part"
    operand: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_expression(self.operand))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.operand,)

    def to_symbolic(self) -> str:
        return f"max(-{self.operand.to_symbolic()}, 0)"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operand": self.operand.to_dict()}


@dataclass(frozen=True, slots=True)
class Absolute(ExpressionNode):
    """Absolute value ``|operand|`` preserving units."""

    node_type: ClassVar[str] = "absolute"
    operand: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_expression(self.operand))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.operand,)

    def to_symbolic(self) -> str:
        return f"|{self.operand.to_symbolic()}|"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operand": self.operand.to_dict()}


@dataclass(frozen=True, slots=True)
class Round(ExpressionNode):
    """Contractual rounding stage node reusing Core :class:`RoundingMode` (never elided by simplification)."""

    node_type: ClassVar[str] = "round"
    operand: ExpressionNode
    decimals: int
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_expression(self.operand))
        if isinstance(self.decimals, bool) or not isinstance(self.decimals, int):
            raise TypeError("Round.decimals must be an int")
        if self.decimals < -12 or self.decimals > 28:
            raise PrimitiveDomainError(f"Round.decimals must be between -12 and 28 (got {self.decimals})")
        mode = (
            self.rounding_mode
            if isinstance(self.rounding_mode, RoundingMode)
            else RoundingMode(self.rounding_mode)
        )
        object.__setattr__(self, "rounding_mode", mode)

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.operand,)

    def to_symbolic(self) -> str:
        return f"round({self.operand.to_symbolic()}, {self.decimals}, {self.rounding_mode.value})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.node_type,
            "operand": self.operand.to_dict(),
            "decimals": self.decimals,
            "rounding_mode": self.rounding_mode.value,
        }
