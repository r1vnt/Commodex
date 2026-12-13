"""Price basis conventions distinguishing outright, differential, and relative quotes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .enums import PriceBasisKind

__all__ = ["PriceBasisRule"]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


_RELATIVE_KINDS = frozenset(
    {
        PriceBasisKind.DIFFERENTIAL,
        PriceBasisKind.RELATIVE_PERCENTAGE,
        PriceBasisKind.BASIS_POINTS,
        PriceBasisKind.RATIO,
    }
)


@dataclass(frozen=True, slots=True)
class PriceBasisRule:
    """Declarative rule defining whether a quote is outright, differential, or relative."""

    kind: PriceBasisKind | str = PriceBasisKind.OUTRIGHT
    benchmark_id: str | None = None
    reference_unit: str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", PriceBasisKind(self.kind))
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "reference_unit", _opt_text(self.reference_unit, "reference_unit"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def is_relative(self) -> bool:
        """Return ``True`` for differentials, percentages of benchmark, basis points, and ratios."""
        return cast(PriceBasisKind, self.kind) in _RELATIVE_KINDS
