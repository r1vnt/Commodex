"""Ordered price relationships."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .enums import UnderlyingType

if TYPE_CHECKING:
    from .types import UnderlyingSpecification


@dataclass(frozen=True, slots=True)
class SpreadUnderlying:
    left: UnderlyingSpecification
    right: UnderlyingSpecification
    underlying_type: UnderlyingType = UnderlyingType.SPREAD

    def __post_init__(self):
        from .types import UnderlyingSpecification

        if not all(isinstance(c, UnderlyingSpecification) for c in self.components):
            raise TypeError("Expected two underlying specifications")
        kind = UnderlyingType(self.underlying_type)
        if kind not in (UnderlyingType.SPREAD, UnderlyingType.RATIO):
            raise ValueError("Expected a spread or ratio")
        object.__setattr__(self, "underlying_type", kind)

    @property
    def components(self):
        return self.left, self.right
