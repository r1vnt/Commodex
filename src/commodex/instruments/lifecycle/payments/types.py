"""Immutable payment terms, evidence and instrument-level state."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.settlement.types import CashObligation
from ...specifications.identifiers import InstrumentId, _text
from ..types import LifecycleEvent, TemporalPoint, _opt_text, _temporal_point


class PaymentKind(StrEnum):
    PAYMENT = "payment"
    PREMIUM = "premium"
    INSTALMENT = "instalment"


class PaymentEventKind(StrEnum):
    INVOICE_ISSUED = "invoice_issued"
    PROVISIONAL_INVOICE = "provisional_invoice"
    FINAL_INVOICE = "final_invoice"
    INVOICE_ADJUSTMENT = "invoice_adjustment"
    PREMIUM_DUE = "premium_due"
    INSTALMENT_DUE = "instalment_due"
    PAYMENT_DUE = "payment_due"
    PREPAYMENT = "prepayment"
    PARTIAL_PAYMENT = "partial_payment"
    PAYMENT_CONFIRMED = "payment_confirmed"
    PAYMENT_OVERDUE = "payment_overdue"
    PAYMENT_FAILURE = "payment_failure"
    CREDIT_NOTE = "credit_note"
    DEBIT_NOTE = "debit_note"
    FINAL_TRUE_UP = "final_true_up"
    REFUND_CONFIRMED = "refund_confirmed"


@dataclass(frozen=True, slots=True)
class PaymentSchedule:
    """One independently payable obligation with an optional precise deadline."""

    obligation: CashObligation
    kind: PaymentKind = PaymentKind.PAYMENT
    invoice_required: bool = False
    due_at: TemporalPoint | None = None
    parent_obligation_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.obligation, CashObligation):
            raise TypeError("Expected a Core CashObligation")
        object.__setattr__(self, "kind", PaymentKind(self.kind))
        if type(self.invoice_required) is not bool:
            raise TypeError("invoice_required must be boolean")
        due = _temporal_point(self.due_at, "due_at")
        if due is None:
            due = self.obligation.due_date
        elif type(due) is date and due != self.obligation.due_date:
            raise ValueError("Due date conflicts with cash obligation")
        object.__setattr__(self, "due_at", due)
        if self.parent_obligation_id is not None:
            if self.kind != PaymentKind.INSTALMENT:
                raise ValueError("Only instalments can reference a split obligation")
            object.__setattr__(self, "parent_obligation_id", _text(
                self.parent_obligation_id, "parent_obligation_id"))

    @property
    def obligation_id(self):
        return self.obligation.obligation_id

    @property
    def due_kind(self):
        return {
            PaymentKind.PREMIUM: PaymentEventKind.PREMIUM_DUE,
            PaymentKind.INSTALMENT: PaymentEventKind.INSTALMENT_DUE,
            PaymentKind.PAYMENT: PaymentEventKind.PAYMENT_DUE,
        }[self.kind]


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentRecord:
    """One reported event. Record IDs identify source documents or transfer allocations."""

    record_id: str
    obligation_id: str
    kind: PaymentEventKind
    occurred_at: TemporalPoint
    source_id: str
    currency: str
    amount: Decimal | None = None
    evidence_reference: str | None = None
    reason: str | None = None
    invoice_id: str | None = None

    def __post_init__(self):
        for name in ("record_id", "obligation_id", "source_id", "currency"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        for name in ("reason", "evidence_reference", "invoice_id"):
            object.__setattr__(self, name, _opt_text(getattr(self, name), name))
        object.__setattr__(self, "kind", PaymentEventKind(self.kind))
        at = _temporal_point(self.occurred_at, "occurred_at")
        if at is None:
            raise ValueError("An occurrence date or timestamp is required")
        object.__setattr__(self, "occurred_at", at)
        if self.amount is not None:
            if isinstance(self.amount, bool) or not isinstance(self.amount, (Decimal, int)):
                raise TypeError("Amounts must be Decimal or int")
            amount = Decimal(self.amount)
            if not amount.is_finite():
                raise ValueError("Non-finite amount")
            object.__setattr__(self, "amount", amount)


@dataclass(frozen=True, slots=True)
class PaymentState:
    instrument_id: InstrumentId
    schedules: tuple[PaymentSchedule, ...] = ()
    records: tuple[PaymentRecord, ...] = ()

    def __post_init__(self):
        from .validation import validate_payment_state

        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "schedules", tuple(self.schedules))
        object.__setattr__(self, "records", tuple(self.records))
        validate_payment_state(self)

    def schedule(self, obligation_id: str) -> PaymentSchedule:
        for item in self.schedules:
            if item.obligation_id == obligation_id:
                return item
        raise KeyError(f"Unknown payment obligation {obligation_id!r}")

    def reconcile(self, *, as_of=None):
        from .reconciliation import reconcile_payments

        return reconcile_payments(self, as_of=as_of)

    @property
    def is_complete(self) -> bool:
        return self.reconcile().is_complete


@dataclass(frozen=True, slots=True)
class PaymentActionResult:
    state: PaymentState
    event: LifecycleEvent
    record: PaymentRecord
