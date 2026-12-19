"""Physical commodity delivery payoff result component (Section 33.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..settlement.types import ObligationDirection
from .types import PayoffComponentResult, ResultCategory

__all__ = ("PhysicalResultComponent",)


@dataclass(frozen=True, kw_only=True)
class PhysicalResultComponent(PayoffComponentResult):
    """Physical commodity delivery component (e.g. delivery of 1,000 bbl crude or 10,000 MWh power)."""

    category: ResultCategory = ResultCategory.PHYSICAL
    commodity_reference: str
    quantity: Decimal
    unit: str  # type: ignore[assignment]
    direction: ObligationDirection = ObligationDirection.DELIVER
    delivery_location: str | None = None
    quality_grade: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", ResultCategory.PHYSICAL)
        object.__setattr__(self, "commodity_reference", _text(self.commodity_reference, "commodity_reference"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"PhysicalResultComponent.quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        d = (
            self.direction
            if isinstance(self.direction, ObligationDirection)
            else ObligationDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", d)
        if self.delivery_location is not None:
            object.__setattr__(self, "delivery_location", _text(self.delivery_location, "delivery_location"))
        if self.quality_grade is not None:
            object.__setattr__(self, "quality_grade", _text(self.quality_grade, "quality_grade"))
        super().__post_init__()
