"""Variable, ObservableValue, and ContractParameter expression nodes (Section 6.2 & 6.4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..primitives.dimensional import validate_unit_string
from .base import ExpressionNode

__all__ = (
    "Variable",
    "ObservableValue",
    "ContractParameter",
)


def _validate_opt_unit(unit: str | None) -> str | None:
    if unit is None:
        return None
    u = _text(unit, "expected_unit")
    validate_unit_string(u)
    return u


@dataclass(frozen=True, slots=True)
class Variable(ExpressionNode):
    """Named variable resolved from the evaluation environment or context."""

    node_type: ClassVar[str] = "variable"
    name: str
    expected_unit: str | None = None

    def __post_init__(self) -> None:
        n = _text(self.name, "name")
        if n.startswith("_"):
            raise ValueError(f"Variable names starting with '_' are forbidden: {n!r}")
        object.__setattr__(self, "name", n)
        object.__setattr__(self, "expected_unit", _validate_opt_unit(self.expected_unit))

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        return self.name if self.expected_unit is None else f"{self.name}[{self.expected_unit}]"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.node_type, "name": self.name}
        if self.expected_unit is not None:
            out["unit"] = self.expected_unit
        return out


@dataclass(frozen=True, slots=True)
class ObservableValue(ExpressionNode):
    """Reference to an external market, physical, or benchmark observation (Section 6.4 wire type: ``observable``)."""

    node_type: ClassVar[str] = "observable"
    reference: str
    expected_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference", _text(self.reference, "reference"))
        object.__setattr__(self, "expected_unit", _validate_opt_unit(self.expected_unit))

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        base = f"obs({self.reference})"
        return base if self.expected_unit is None else f"{base}[{self.expected_unit}]"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.node_type, "reference": self.reference}
        if self.expected_unit is not None:
            out["unit"] = self.expected_unit
        return out


@dataclass(frozen=True, slots=True)
class ContractParameter(ExpressionNode):
    """Reference to a contractual parameter such as strike, quantity, or cap (Section 6.4: ``contract_parameter``)."""

    node_type: ClassVar[str] = "contract_parameter"
    name: str
    expected_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        object.__setattr__(self, "expected_unit", _validate_opt_unit(self.expected_unit))

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        base = f"param({self.name})"
        return base if self.expected_unit is None else f"{base}[{self.expected_unit}]"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.node_type, "name": self.name}
        if self.expected_unit is not None:
            out["unit"] = self.expected_unit
        return out
