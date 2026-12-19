"""Service provision payoff result component (storage, pipeline capacity, transportation) (Section 33.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..settlement.types import ObligationDirection
from .types import PayoffComponentResult, ResultCategory

__all__ = ("ServiceResultComponent",)


@dataclass(frozen=True, kw_only=True)
class ServiceResultComponent(PayoffComponentResult):
    """Operational commodity service outcome (e.g. reserved storage or pipeline capacity right)."""

    category: ResultCategory = ResultCategory.SERVICE
    service_type: str
    facility_reference: str
    quantity: Decimal
    unit: str  # type: ignore[assignment]
    direction: ObligationDirection = ObligationDirection.PROVIDE

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", ResultCategory.SERVICE)
        object.__setattr__(self, "service_type", _text(self.service_type, "service_type"))
        object.__setattr__(self, "facility_reference", _text(self.facility_reference, "facility_reference"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"ServiceResultComponent.quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        d = (
            self.direction
            if isinstance(self.direction, ObligationDirection)
            else ObligationDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", d)
        super().__post_init__()
