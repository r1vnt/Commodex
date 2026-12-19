"""Monetary cash settlement outcome for downstream cashflows binding (Section 32.1 & 32.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..linear.base import _normalize_ccy
from ..primitives.types import _exact_decimal
from .types import BaseSettlementOutcome, ObligationDirection, SettlementOutcomeKind

__all__ = ("CashSettlementOutcome",)


@dataclass(frozen=True, kw_only=True)
class CashSettlementOutcome(BaseSettlementOutcome):
    """Contractual monetary discharge preserving signed amount, currency, and payment timing reference."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.CASH
    amount: Decimal
    currency: str
    direction: ObligationDirection | None = None
    payment_schedule_reference: str | None = None
    fx_reference: str | None = None
    fx_rate_applied: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.CASH)
        amt = _exact_decimal(self.amount, "amount")
        object.__setattr__(self, "amount", amt)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.direction is None:
            inferred = ObligationDirection.RECEIVE if amt >= Decimal("0") else ObligationDirection.PAY
            object.__setattr__(self, "direction", inferred)
        else:
            d = (
                self.direction
                if isinstance(self.direction, ObligationDirection)
                else ObligationDirection(str(self.direction))
            )
            object.__setattr__(self, "direction", d)
        if self.payment_schedule_reference is not None:
            object.__setattr__(
                self, "payment_schedule_reference", _text(self.payment_schedule_reference, "payment_schedule_reference")
            )
        if self.fx_reference is not None:
            object.__setattr__(self, "fx_reference", _text(self.fx_reference, "fx_reference"))
        if self.fx_rate_applied is not None:
            fx = _exact_decimal(self.fx_rate_applied, "fx_rate_applied")
            if fx <= Decimal("0"):
                raise ValueError("fx_rate_applied must be > 0")
            object.__setattr__(self, "fx_rate_applied", fx)
        super().__post_init__()
