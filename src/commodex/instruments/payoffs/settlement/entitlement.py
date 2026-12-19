"""Transferable entitlement settlement outcome (carbon allowances, certificates, warrants) (Section 32.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .types import BaseSettlementOutcome, ObligationDirection, SettlementOutcomeKind

__all__ = ("EntitlementSettlementOutcome",)


@dataclass(frozen=True, kw_only=True)
class EntitlementSettlementOutcome(BaseSettlementOutcome):
    """Contractual transfer of a registry-tracked entitlement (carbon allowance, REC, warehouse warrant)."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.ENTITLEMENT
    entitlement_reference: str
    quantity: Decimal
    unit: str
    direction: ObligationDirection = ObligationDirection.DELIVER
    registry_reference: str | None = None
    vintage: str | None = None
    scheme_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.ENTITLEMENT)
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"EntitlementSettlementOutcome.quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        d = (
            self.direction
            if isinstance(self.direction, ObligationDirection)
            else ObligationDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", d)
        for attr in ("registry_reference", "vintage", "scheme_reference"):
            v = getattr(self, attr)
            if v is not None:
                object.__setattr__(self, attr, _text(v, attr))
        super().__post_init__()
