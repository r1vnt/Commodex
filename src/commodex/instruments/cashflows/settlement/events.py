"""Immutable external payment event records and recognised contractual settlement adjustments."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import SettlementMethod
from ..identifiers import (
    CashFlowId,
    CurrencyCode,
    InvoiceId,
    ObligationId,
    PaymentId,
)
from ..money import _exact_decimal
from ..references import PartyReference
from .enums import PaymentEventKind

__all__ = (
    "SettlementPaymentEvent",
    "RecognisedAdjustment",
)

_ZERO = Decimal("0")


def _req_utc(dt: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(dt, UTCTimestamp):
        return dt.value
    if isinstance(dt, datetime):
        return UTCTimestamp(dt).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementPaymentEvent:
    """External payment event record preserving source system, transaction ID, and settlement lifecycle state."""

    event_id: str
    payment_id: PaymentId
    kind: PaymentEventKind
    event_timestamp: datetime
    amount: Decimal
    currency: CurrencyCode
    payer: PartyReference
    receiver: PartyReference
    source_system: str
    external_transaction_id: str | None = None
    value_date: date | None = None
    settlement_method: SettlementMethod = SettlementMethod.CASH_WIRE
    target_cashflow_id: CashFlowId | None = None
    target_invoice_id: InvoiceId | None = None
    target_obligation_id: ObligationId | None = None
    prior_event_id: str | None = None
    reason: str | None = None
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _text(self.event_id, "event_id"))
        pid = self.payment_id if isinstance(self.payment_id, PaymentId) else PaymentId(str(self.payment_id))
        k = self.kind if isinstance(self.kind, PaymentEventKind) else PaymentEventKind(str(self.kind))
        ts = _req_utc(self.event_timestamp, "event_timestamp")
        amt = _exact_decimal(self.amount, "SettlementPaymentEvent.amount")
        if amt < _ZERO:
            raise ValueError(f"SettlementPaymentEvent.amount must be >= 0 (got {amt})")
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        src = _text(self.source_system, "source_system")
        sm = (
            self.settlement_method
            if isinstance(self.settlement_method, SettlementMethod)
            else SettlementMethod(str(self.settlement_method))
        )
        if self.value_date is not None and type(self.value_date) is not date:
            raise TypeError("value_date must be a datetime.date or None")

        object.__setattr__(self, "payment_id", pid)
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "event_timestamp", ts)
        object.__setattr__(self, "amount", amt)
        object.__setattr__(self, "currency", curr)
        object.__setattr__(self, "source_system", src)
        object.__setattr__(self, "settlement_method", sm)
        if self.external_transaction_id is not None:
            object.__setattr__(
                self, "external_transaction_id", _text(self.external_transaction_id, "external_transaction_id")
            )
        if self.target_cashflow_id is not None and not isinstance(self.target_cashflow_id, CashFlowId):
            object.__setattr__(self, "target_cashflow_id", CashFlowId(str(self.target_cashflow_id)))
        if self.target_invoice_id is not None and not isinstance(self.target_invoice_id, InvoiceId):
            object.__setattr__(self, "target_invoice_id", InvoiceId(str(self.target_invoice_id)))
        if self.target_obligation_id is not None and not isinstance(self.target_obligation_id, ObligationId):
            object.__setattr__(self, "target_obligation_id", ObligationId(str(self.target_obligation_id)))
        if self.prior_event_id is not None:
            object.__setattr__(self, "prior_event_id", _text(self.prior_event_id, "prior_event_id"))
        object.__setattr__(
            self,
            "attributes",
            MappingProxyType({str(k): v for k, v in sorted(self.attributes.items(), key=lambda kv: str(kv[0]))})
            if self.attributes
            else MappingProxyType({}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class RecognisedAdjustment:
    """Contractually recognised adjustment (signed: negative reduces due amount, positive increases due amount)."""

    adjustment_id: str
    target_obligation_key: str
    signed_amount: Decimal
    currency: CurrencyCode
    effective_date: date
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "adjustment_id", _text(self.adjustment_id, "adjustment_id"))
        object.__setattr__(self, "target_obligation_key", _text(self.target_obligation_key, "target_obligation_key"))
        object.__setattr__(self, "signed_amount", _exact_decimal(self.signed_amount, "signed_amount"))
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        object.__setattr__(self, "currency", curr)
        if type(self.effective_date) is not date:
            raise TypeError("effective_date must be a datetime.date")
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
