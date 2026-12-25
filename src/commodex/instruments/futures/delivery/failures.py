"""Delivery failures and the compensation supplied for them.

A failure is a record: who failed, what, when and how much it affects. The
compensation is supplied (by the exchange, an arbitration or an agreement)
with its source; nothing here calculates a penalty or a replacement cost.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ...cashflows.base import CashFlow
from ...cashflows.contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ...cashflows.enums import CustomCashFlowType
from ...cashflows.metadata import CashFlowMetadata
from ...cashflows.references import PartyReference
from ..exceptions import FuturesValidationError
from ..types import exact_decimal

__all__ = ["DELIVERY_COMPENSATION", "DeliveryFailure", "FailureKind", "SuppliedCompensation"]

DELIVERY_COMPENSATION = CustomCashFlowType(code="futures_delivery_compensation")


class FailureKind(StrEnum):
    FAILED_TENDER = "failed_tender"  # the seller did not deliver what it tendered
    LATE_DELIVERY = "late_delivery"
    QUALITY_REJECTED = "quality_rejected"  # inspection found the commodity not deliverable
    QUANTITY_SHORTFALL = "quantity_shortfall"
    DOCUMENTS_MISSING = "documents_missing"
    NON_PAYMENT = "non_payment"  # the buyer did not pay the invoice


@dataclass(frozen=True, slots=True, kw_only=True)
class SuppliedCompensation:
    amount: Decimal
    currency: str
    payer: PartyReference
    receiver: PartyReference
    determined_by: str  # the exchange, an arbitrator, an agreement
    reference: str
    determined_at: datetime | None = None  # when it was determined; None counts from the failure's detection

    def __post_init__(self):
        object.__setattr__(self, "amount", exact_decimal(self.amount, "amount", positive=True, allow_zero=False))
        if not self.determined_by.strip() or not self.reference.strip():
            raise FuturesValidationError("Compensation names who determined it and a reference")


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryFailure:
    failure_id: str
    kind: FailureKind
    instrument_id: str
    obligation_id: str
    party_at_fault: PartyReference
    detected_at: datetime
    reason: str
    quantity_affected: Decimal | None = None
    unit: str | None = None
    evidence: tuple[str, ...] = ()  # inspection reports, notices
    compensation: SuppliedCompensation | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", FailureKind(self.kind))
        if not isinstance(self.detected_at, datetime) or self.detected_at.utcoffset() is None:
            raise FuturesValidationError("detected_at must be timezone-aware")
        if not self.reason.strip():
            raise FuturesValidationError("A failure states its reason")
        if self.quantity_affected is not None:
            object.__setattr__(self, "quantity_affected", exact_decimal(self.quantity_affected, "quantity_affected",
                                                                        positive=True, allow_zero=False))
            if not self.unit:
                raise FuturesValidationError("An affected quantity states its unit")
        if self.kind is FailureKind.QUALITY_REJECTED and not self.evidence:
            raise FuturesValidationError("A quality rejection cites its inspection evidence")
        object.__setattr__(self, "evidence", tuple(self.evidence))
        if self.compensation is not None and self.compensation.payer != self.party_at_fault:
            raise FuturesValidationError("Compensation is paid by the party at fault")

    def compensate(self, compensation: SuppliedCompensation) -> DeliveryFailure:
        from dataclasses import replace

        if self.compensation is not None:
            raise FuturesValidationError(f"Failure {self.failure_id} already has compensation on record")
        return replace(self, compensation=compensation)

    def cashflow(self, *, payment_date: date | None) -> CashFlow | None:
        c = self.compensation
        if c is None:
            return None
        return build_fixed_cashflow(FixedCashFlowSpec(
            cashflow_id=f"{self.failure_id}:compensation", instrument_id=self.instrument_id, currency=c.currency,
            payer=c.payer, receiver=c.receiver, payment_date=payment_date, fixed_amount=c.amount,
            cashflow_type=DELIVERY_COMPENSATION, obligation_id=self.obligation_id,
            metadata=CashFlowMetadata(attributes={"failure": self.kind.value, "determined_by": c.determined_by,
                                                  "reference": c.reference})),
            perspective_party=c.receiver)
