"""ExpressionReference node allowing modular sub-expression reuse with cycle detection (Section 6.1 & 6.6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from .base import ExpressionNode

__all__ = ("ExpressionReference",)


@dataclass(frozen=True, slots=True)
class ExpressionReference(ExpressionNode):
    """Reference to another named expression in an explicit reference registry."""

    node_type: ClassVar[str] = "expression_reference"
    reference_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference_id", _text(self.reference_id, "reference_id"))

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        return f"ref({self.reference_id})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "reference_id": self.reference_id}
