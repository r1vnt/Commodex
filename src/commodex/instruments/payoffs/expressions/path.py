"""Path-dependent observation expression nodes: PathMaximum, PathMinimum, ObservationCount (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..primitives.dimensional import validate_unit_string
from .base import ExpressionNode

__all__ = (
    "PathMaximum",
    "PathMinimum",
    "ObservationCount",
)


def _opt_unit(unit: str | None) -> str | None:
    if unit is None:
        return None
    u = _text(unit, "expected_unit")
    validate_unit_string(u)
    return u


@dataclass(frozen=True, slots=True)
class PathMaximum(ExpressionNode):
    """Maximum observed value along a referenced observation path."""

    node_type: ClassVar[str] = "path_maximum"
    reference: str
    expected_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference", _text(self.reference, "reference"))
        object.__setattr__(self, "expected_unit", _opt_unit(self.expected_unit))

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        unit = f"[{self.expected_unit}]" if self.expected_unit else ""
        return f"path_max({self.reference}){unit}"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.node_type, "reference": self.reference}
        if self.expected_unit is not None:
            out["unit"] = self.expected_unit
        return out


@dataclass(frozen=True, slots=True)
class PathMinimum(ExpressionNode):
    """Minimum observed value along a referenced observation path."""

    node_type: ClassVar[str] = "path_minimum"
    reference: str
    expected_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference", _text(self.reference, "reference"))
        object.__setattr__(self, "expected_unit", _opt_unit(self.expected_unit))

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        unit = f"[{self.expected_unit}]" if self.expected_unit else ""
        return f"path_min({self.reference}){unit}"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.node_type, "reference": self.reference}
        if self.expected_unit is not None:
            out["unit"] = self.expected_unit
        return out


@dataclass(frozen=True, slots=True)
class ObservationCount(ExpressionNode):
    """Count of eligible realised observations along a referenced observation path (dimensionless)."""

    node_type: ClassVar[str] = "observation_count"
    reference: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference", _text(self.reference, "reference"))

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        return f"obs_count({self.reference})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.node_type, "reference": self.reference}
