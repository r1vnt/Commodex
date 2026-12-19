"""Entitlement transfer payoff result component (carbon allowances, RECs, warrants) (Section 33.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..settlement.types import ObligationDirection
from .types import PayoffComponentResult, ResultCategory

__all__ = ("EntitlementResultComponent",)


@dataclass(frozen=True, kw_only=True)
class EntitlementResultComponent(PayoffComponentResult):
    """Registry entitlement transfer outcome (e.g. transfer of 100 carbon certificates)."""

    category: ResultCategory = ResultCategory.ENTITLEMENT
    entitlement_reference: str
    quantity: Decimal
    unit: str  # type: ignore[assignment]
    direction: ObligationDirection = ObligationDirection.DELIVER
    registry_reference: str | None = None
    vintage: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", ResultCategory.ENTITLEMENT)
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"EntitlementResultComponent.quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        d = (
            self.direction
            if isinstance(self.direction, ObligationDirection)
            else ObligationDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", d)
        if self.registry_reference is not None:
            object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        if self.vintage is not None:
            object.__setattr__(self, "vintage", _text(self.vintage, "vintage"))
        super().__post_init__()
