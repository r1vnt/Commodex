"""Declarative Piecewise expression node with ordered region conditions (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ..primitives.types import PrimitiveDomainError
from .base import ExpressionNode, coerce_expression

__all__ = (
    "PiecewiseCase",
    "Piecewise",
)


@dataclass(frozen=True, slots=True)
class PiecewiseCase:
    """Single region rule pairing a boolean condition with its payoff expression."""

    condition: ExpressionNode
    expression: ExpressionNode
    label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "condition", coerce_expression(self.condition))
        object.__setattr__(self, "expression", coerce_expression(self.expression))

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "condition": self.condition.to_dict(),
            "expression": self.expression.to_dict(),
        }
        if self.label is not None:
            out["label"] = self.label
        return out


@dataclass(frozen=True, slots=True)
class Piecewise(ExpressionNode):
    """Short-circuiting piecewise region payoff evaluating the first matching case or optional default."""

    node_type: ClassVar[str] = "piecewise"
    cases: tuple[PiecewiseCase, ...]
    default: ExpressionNode | None = None

    def __post_init__(self) -> None:
        items = tuple(self.cases)
        if not items:
            raise PrimitiveDomainError("Piecewise requires at least one PiecewiseCase")
        for item in items:
            if not isinstance(item, PiecewiseCase):
                raise TypeError("Piecewise.cases entries must be PiecewiseCase instances")
        object.__setattr__(self, "cases", items)
        if self.default is not None:
            object.__setattr__(self, "default", coerce_expression(self.default))

    def children(self) -> tuple[ExpressionNode, ...]:
        nodes: list[ExpressionNode] = []
        for case in self.cases:
            nodes.append(case.condition)
            nodes.append(case.expression)
        if self.default is not None:
            nodes.append(self.default)
        return tuple(nodes)

    def to_symbolic(self) -> str:
        parts = [f"{c.condition.to_symbolic()} => {c.expression.to_symbolic()}" for c in self.cases]
        if self.default is not None:
            parts.append(f"else => {self.default.to_symbolic()}")
        return "piecewise(" + "; ".join(parts) + ")"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "type": self.node_type,
            "cases": [c.to_dict() for c in self.cases],
        }
        if self.default is not None:
            out["default"] = self.default.to_dict()
        return out
