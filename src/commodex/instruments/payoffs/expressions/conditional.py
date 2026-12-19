"""Short-circuiting conditional IfElse expression node (Section 6.2 & 6.6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from .base import ExpressionNode, coerce_expression

__all__ = ("IfElse",)


@dataclass(frozen=True, slots=True)
class IfElse(ExpressionNode):
    """Short-circuiting conditional node evaluating only the selected branch."""

    node_type: ClassVar[str] = "if_else"
    condition: ExpressionNode
    if_true: ExpressionNode
    if_false: ExpressionNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "condition", coerce_expression(self.condition))
        object.__setattr__(self, "if_true", coerce_expression(self.if_true))
        object.__setattr__(self, "if_false", coerce_expression(self.if_false))

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.condition, self.if_true, self.if_false)

    def to_symbolic(self) -> str:
        return (
            f"if({self.condition.to_symbolic()} ? "
            f"{self.if_true.to_symbolic()} : {self.if_false.to_symbolic()})"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.node_type,
            "condition": self.condition.to_dict(),
            "if_true": self.if_true.to_dict(),
            "if_false": self.if_false.to_dict(),
        }
