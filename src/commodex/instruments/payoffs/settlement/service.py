"""Service provision settlement outcome (storage, pipeline capacity, tolling, transportation) (Section 32.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .types import BaseSettlementOutcome, ObligationDirection, SettlementOutcomeKind

__all__ = ("ServiceSettlementOutcome",)


@dataclass(frozen=True, kw_only=True)
class ServiceSettlementOutcome(BaseSettlementOutcome):
    """Contractual operational service obligation (e.g. storage injection right or pipeline capacity)."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.SERVICE
    service_type: str
    facility_reference: str
    quantity: Decimal
    unit: str
    direction: ObligationDirection = ObligationDirection.PROVIDE
    service_period_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.SERVICE)
        object.__setattr__(self, "service_type", _text(self.service_type, "service_type"))
        object.__setattr__(self, "facility_reference", _text(self.facility_reference, "facility_reference"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"ServiceSettlementOutcome.quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        d = (
            self.direction
            if isinstance(self.direction, ObligationDirection)
            else ObligationDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", d)
        if self.service_period_reference is not None:
            object.__setattr__(
                self, "service_period_reference", _text(self.service_period_reference, "service_period_reference")
            )
        super().__post_init__()
