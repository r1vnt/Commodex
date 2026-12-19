"""Scalar (dimensionless or index-point) payoff result component (Section 33.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .types import PayoffComponentResult, ResultCategory

__all__ = ("ScalarResultComponent",)


@dataclass(frozen=True, kw_only=True)
class ScalarResultComponent(PayoffComponentResult):
    """Calculated dimensionless or index-point payoff (e.g. HDD index points, ratio, return)."""

    category: ResultCategory = ResultCategory.SCALAR
    value: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", ResultCategory.SCALAR)
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        super().__post_init__()
