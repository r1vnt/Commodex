"""Declarative aggregation expression nodes: Sum, Product, ArithmeticMean, WeightedMean (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ..primitives.types import PrimitiveDomainError
from .base import ExpressionNode, coerce_expression

__all__ = (
    "Sum",
    "Product",
    "ArithmeticMean",
    "WeightedMean",
)


def _unpack_items(args: tuple[Any, ...], name: str) -> tuple[ExpressionNode, ...]:
    if len(args) == 1 and isinstance(args[0], (tuple, list)):
        items = tuple(coerce_expression(x) for x in args[0])
    else:
        items = tuple(coerce_expression(x) for x in args)
    if not items:
        raise PrimitiveDomainError(f"{name} requires at least one operand")
    return items


@dataclass(frozen=True, slots=True, init=False)
class Sum(ExpressionNode):
    """Unit-aware summation across explicit expression operands."""

    node_type: ClassVar[str] = "sum"
    operands: tuple[ExpressionNode, ...]

    def __init__(self, *operands: Any) -> None:
        object.__setattr__(self, "operands", _unpack_items(operands, "Sum"))

    def children(self) -> tuple[ExpressionNode, ...]:
        return self.operands

    def to_symbolic(self) -> str:
        return f"sum({', '.join(op.to_symbolic() for op in self.operands)})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [op.to_dict() for op in self.operands]}


@dataclass(frozen=True, slots=True, init=False)
class Product(ExpressionNode):
    """Unit-aware product across explicit expression operands."""

    node_type: ClassVar[str] = "product"
    operands: tuple[ExpressionNode, ...]

    def __init__(self, *operands: Any) -> None:
        object.__setattr__(self, "operands", _unpack_items(operands, "Product"))

    def children(self) -> tuple[ExpressionNode, ...]:
        return self.operands

    def to_symbolic(self) -> str:
        return f"prod({', '.join(op.to_symbolic() for op in self.operands)})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [op.to_dict() for op in self.operands]}


@dataclass(frozen=True, slots=True, init=False)
class ArithmeticMean(ExpressionNode):
    """Unit-aware arithmetic mean ``(1/n) * sum(x_i)``."""

    node_type: ClassVar[str] = "arithmetic_mean"
    operands: tuple[ExpressionNode, ...]

    def __init__(self, *operands: Any) -> None:
        object.__setattr__(self, "operands", _unpack_items(operands, "ArithmeticMean"))

    def children(self) -> tuple[ExpressionNode, ...]:
        return self.operands

    def to_symbolic(self) -> str:
        return f"mean({', '.join(op.to_symbolic() for op in self.operands)})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "operands": [op.to_dict() for op in self.operands]}


@dataclass(frozen=True, slots=True)
class WeightedMean(ExpressionNode):
    """Unit-aware weighted average ``sum(w_i * x_i) / sum(w_i)``."""

    node_type: ClassVar[str] = "weighted_mean"
    values: tuple[ExpressionNode, ...]
    weights: tuple[ExpressionNode, ...]

    def __post_init__(self) -> None:
        vals = tuple(coerce_expression(v) for v in self.values)
        wts = tuple(coerce_expression(w) for w in self.weights)
        if not vals:
            raise PrimitiveDomainError("WeightedMean requires at least one value")
        if len(vals) != len(wts):
            raise PrimitiveDomainError(
                f"WeightedMean values length ({len(vals)}) must equal weights length ({len(wts)})"
            )
        object.__setattr__(self, "values", vals)
        object.__setattr__(self, "weights", wts)

    def children(self) -> tuple[ExpressionNode, ...]:
        return self.values + self.weights

    def to_symbolic(self) -> str:
        v_str = ", ".join(v.to_symbolic() for v in self.values)
        w_str = ", ".join(w.to_symbolic() for w in self.weights)
        return f"weighted_mean([{v_str}], [{w_str}])"

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.node_type,
            "values": [v.to_dict() for v in self.values],
            "weights": [w.to_dict() for w in self.weights],
        }
