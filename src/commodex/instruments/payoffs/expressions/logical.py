"""Declarative boolean logical expression nodes: And, Or, Not (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ..primitives.types import PrimitiveDomainError
from .base import ExpressionNode, coerce_expression

__all__ = (
    "And",
    "Or",
    "Not",
)


def _unpack_bool_operands(args: tuple[Any, ...], name: str) -> tuple[ExpressionNode, ...]:
    if len(args) == 1 and isinstance(args[0], (tuple, list)):
        items = tuple(coerce_expression(x) for x in args[0])
    else:
        items = tuple(coerce_expression(x) for x in args)
    if not items:
        raise PrimitiveDomainError(f"{name} requires at least one operand")
    return items


@dataclass(frozen=True, slots=True, init=False)
class And(ExpressionNode):
    """Short-circuiting logical conjunction across one or more boolean expressions."""

    node_type: ClassVar[str] = "and"
    operands: tuple[ExpressionNode, ...]

    def __init__(self, *operands: Any) -> None:
        object.__setattr__(self, "operands", _unpack_bool_operands(operands, "And"))

    def children(self) -> tuple[ExpressionNode, ...]:
        return self.operands

    def to_symbolic(self) -> str:
        return "(" + " AND ".join(op.to_symbolic() for op in self.operands) + ")"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [op.to_dict() for op in self.operands]}


@dataclass(frozen=True, slots=True, init=False)
class Or(ExpressionNode):
    """Short-circuiting logical disjunction across one or more boolean expressions."""

    node_type: ClassVar[str] = "or"
    operands: tuple[ExpressionNode, ...]

    def __init__(self, *operands: Any) -> None:
        object.__setattr__(self, "operands", _unpack_bool_operands(operands, "Or"))

    def children(self) -> tuple[ExpressionNode, ...]:
        return self.operands

    def to_symbolic(self) -> str:
        return "(" + " OR ".join(op.to_symbolic() for op in self.operands) + ")"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [op.to_dict() for op in self.operands]}


@dataclass(frozen=True, slots=True)
class Not(ExpressionNode):
    """Logical negation node."""

    node_type: ClassVar[str] = "not"
    operand: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_expression(self.operand))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.operand,)

    def to_symbolic(self) -> str:
        return f"(NOT {self.operand.to_symbolic()})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operand": self.operand.to_dict()}
