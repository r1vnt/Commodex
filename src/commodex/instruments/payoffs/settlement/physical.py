"""Physical commodity delivery settlement outcome (Section 32.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .types import BaseSettlementOutcome, ObligationDirection, SettlementOutcomeKind

__all__ = ("PhysicalSettlementOutcome",)


@dataclass(frozen=True, kw_only=True)
class PhysicalSettlementOutcome(BaseSettlementOutcome):
    """Contractual physical commodity delivery obligation (e.g. crude oil forward or physical PPA)."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.PHYSICAL
    commodity_reference: str
    quantity: Decimal
    unit: str
    direction: ObligationDirection = ObligationDirection.DELIVER
    delivery_location: str | None = None
    quality_grade: str | None = None
    delivery_period_reference: str | None = None
    incoterm: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.PHYSICAL)
        object.__setattr__(self, "commodity_reference", _text(self.commodity_reference, "commodity_reference"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"PhysicalSettlementOutcome.quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        d = (
            self.direction
            if isinstance(self.direction, ObligationDirection)
            else ObligationDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", d)
        for attr in ("delivery_location", "quality_grade", "delivery_period_reference", "incoterm"):
            v = getattr(self, attr)
            if v is not None:
                object.__setattr__(self, attr, _text(v, attr))
        super().__post_init__()
