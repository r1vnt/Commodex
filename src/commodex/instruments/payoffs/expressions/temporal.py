"""Temporal observation expression nodes: TerminalObservation and HistoricalObservation (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..primitives.dimensional import validate_unit_string
from .base import ExpressionNode

__all__ = (
    "TerminalObservation",
    "HistoricalObservation",
)


def _opt_unit(unit: str | None) -> str | None:
    if unit is None:
        return None
    u = _text(unit, "expected_unit")
    validate_unit_string(u)
    return u


@dataclass(frozen=True, slots=True)
class TerminalObservation(ExpressionNode):
    """Terminal observation reference (e.g. expiry settlement price ``S_T``)."""

    node_type: ClassVar[str] = "terminal_observation"
    reference: str
    observation_date: date | None = None
    expected_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference", _text(self.reference, "reference"))
        if self.observation_date is not None and not isinstance(self.observation_date, date):
            raise TypeError("TerminalObservation.observation_date must be a date or None")
        object.__setattr__(self, "expected_unit", _opt_unit(self.expected_unit))

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        suffix = f"@{self.observation_date.isoformat()}" if self.observation_date else ""
        unit = f"[{self.expected_unit}]" if self.expected_unit else ""
        return f"terminal({self.reference}{suffix}){unit}"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.node_type, "reference": self.reference}
        if self.observation_date is not None:
            out["observation_date"] = self.observation_date.isoformat()
        if self.expected_unit is not None:
            out["unit"] = self.expected_unit
        return out


@dataclass(frozen=True, slots=True)
class HistoricalObservation(ExpressionNode):
    """Historical observation reference by non-positive lag offset (``0`` = latest, ``-1`` = prior) or explicit date."""

    node_type: ClassVar[str] = "historical_observation"
    reference: str
    offset: int = 0
    observation_date: date | None = None
    expected_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference", _text(self.reference, "reference"))
        if isinstance(self.offset, bool) or not isinstance(self.offset, int):
            raise TypeError("HistoricalObservation.offset must be an int")
        if self.offset > 0:
            raise ValueError(
                f"HistoricalObservation.offset must be <= 0 to prevent look-ahead bias (got {self.offset})"
            )
        if self.observation_date is not None and not isinstance(self.observation_date, date):
            raise TypeError("HistoricalObservation.observation_date must be a date or None")
        object.__setattr__(self, "expected_unit", _opt_unit(self.expected_unit))

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        loc = f"@{self.observation_date.isoformat()}" if self.observation_date else f"[{self.offset}]"
        unit = f"<{self.expected_unit}>" if self.expected_unit else ""
        return f"historical({self.reference}{loc}){unit}"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "type": self.node_type,
            "reference": self.reference,
            "offset": self.offset,
        }
        if self.observation_date is not None:
            out["observation_date"] = self.observation_date.isoformat()
        if self.expected_unit is not None:
            out["unit"] = self.expected_unit
        return out
