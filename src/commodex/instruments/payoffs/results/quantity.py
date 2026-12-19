"""Quantity payoff result component preserving volume and explicit unit (Section 33.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .types import PayoffComponentResult, ResultCategory

__all__ = ("QuantityResultComponent",)


@dataclass(frozen=True, kw_only=True)
class QuantityResultComponent(PayoffComponentResult):
    """Pure commodity or service quantity outcome preserving unit semantics."""

    category: ResultCategory = ResultCategory.QUANTITY
    quantity: Decimal
    unit: str  # type: ignore[assignment]

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", ResultCategory.QUANTITY)
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        super().__post_init__()
