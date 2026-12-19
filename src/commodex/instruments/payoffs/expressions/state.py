"""StateVariable expression node for path- and state-dependent payoffs (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..primitives.dimensional import validate_unit_string
from .base import ExpressionNode

__all__ = ("StateVariable",)


@dataclass(frozen=True, slots=True)
class StateVariable(ExpressionNode):
    """Reference to a contractual state variable (e.g. cumulative volume, barrier breached flag, storage inventory)."""

    node_type: ClassVar[str] = "state_variable"
    name: str
    expected_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        if self.expected_unit is not None:
            u = _text(self.expected_unit, "expected_unit")
            validate_unit_string(u)
            object.__setattr__(self, "expected_unit", u)

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        base = f"state({self.name})"
        return base if self.expected_unit is None else f"{base}[{self.expected_unit}]"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.node_type, "name": self.name}
        if self.expected_unit is not None:
            out["unit"] = self.expected_unit
        return out
