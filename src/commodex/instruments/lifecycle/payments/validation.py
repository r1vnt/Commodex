"""Replay invariants shared by construction, transitions and reconciliation."""

from dataclasses import dataclass
from decimal import Decimal

from ..types import _compare_same_precision
from .types import PaymentEventKind as Kind, PaymentRecord, PaymentSchedule, PaymentState

INVOICES = {Kind.INVOICE_ISSUED, Kind.PROVISIONAL_INVOICE, Kind.FINAL_INVOICE}
ADJUSTMENTS = {Kind.CREDIT_NOTE, Kind.DEBIT_NOTE, Kind.INVOICE_ADJUSTMENT}
RECEIPTS = {Kind.PARTIAL_PAYMENT, Kind.PREPAYMENT, Kind.PAYMENT_CONFIRMED}
DUE = {Kind.PAYMENT_DUE, Kind.PREMIUM_DUE, Kind.INSTALMENT_DUE}


@dataclass(slots=True)
class _Progress:
    """Temporary state for one obligation. Never net across counterparties or currencies."""

    schedule: PaymentSchedule
    invoiced: Decimal
    received: Decimal = Decimal(0)
    invoice: PaymentRecord | None = None
    last: PaymentRecord | None = None
    due_reported: bool = False
    overdue_reported: bool = False
    failed: bool = False
    needs_true_up: bool = False

    @property
    def balance(self):
        return self.invoiced - self.received

    @property
    def provisional(self):
        return self.invoice is not None and self.invoice.kind == Kind.PROVISIONAL_INVOICE

    def apply(self, record):
        kind, amount = record.kind, record.amount
        if record.currency != self.schedule.obligation.currency:
            raise ValueError("Payment currency differs from obligation")
        timing = _compare_same_precision(record.occurred_at, self.schedule.due_at, label="payment")
        if self.last and record.occurred_at < self.last.occurred_at:
            raise ValueError("Events must be chronological within an obligation")
        if record.invoice_id is not None and (
            self.invoice is None or record.invoice_id != self.invoice.record_id
        ):
            raise ValueError("Reference does not identify the current invoice")
        if kind in INVOICES:
            if amount is None or amount < 0:
                raise ValueError("Expected non-negative invoice total")
            if self.invoice and not (self.provisional and kind == Kind.FINAL_INVOICE):
                raise ValueError("Only a final invoice may replace a provisional invoice")
            self.needs_true_up = self.provisional
            # A final document restates the full total including earlier adjustments.
            self.invoiced = amount
            self.invoice = record
        elif kind in ADJUSTMENTS:
            if not record.invoice_id:
                raise ValueError("An adjustment must identify its invoice")
            if not amount or (kind != Kind.INVOICE_ADJUSTMENT and amount < 0):
                raise ValueError("Expected positive note amount or signed nonzero adjustment")
            self.invoiced += -amount if kind == Kind.CREDIT_NOTE else amount
            if self.invoiced < 0:
                raise ValueError("Credit exceeds invoice total")
        elif kind in RECEIPTS:
            if amount is None or amount <= 0 or amount > self.balance:
                raise ValueError("Receipt must be positive and within outstanding balance")
            if kind == Kind.PARTIAL_PAYMENT and amount == self.balance:
                raise ValueError("Partial payment must leave an outstanding balance")
            if kind == Kind.PREPAYMENT and timing >= 0:
                raise ValueError("Prepayment must precede the due date")
            self.received += amount
            self.failed = False
        elif kind == Kind.REFUND_CONFIRMED:
            if amount is None or not 0 < amount <= -self.balance:
                raise ValueError("Refund exceeds outstanding credit")
            self.received -= amount
        elif kind == Kind.FINAL_TRUE_UP:
            if not self.needs_true_up or amount != self.balance:
                raise ValueError("True-up requires the outstanding difference after final invoicing")
            self.needs_true_up = False
        else:
            if amount is not None or self.balance <= 0:
                raise ValueError("Expected an outstanding obligation and no transfer amount")
            if kind in DUE:
                if kind != self.schedule.due_kind or timing < 0 or self.due_reported:
                    raise ValueError("Invalid or duplicate payment due event")
                self.due_reported = True
            elif kind == Kind.PAYMENT_OVERDUE:
                if timing <= 0 or self.overdue_reported:
                    raise ValueError("Payment must be strictly past due and not already flagged")
                self.overdue_reported = True
            elif kind == Kind.PAYMENT_FAILURE:
                if not record.reason:
                    raise ValueError("A failure reason is required")
                self.failed = True
            else:
                raise ValueError("Unsupported payment event")
        self.last = record


def _replay(state, as_of=None):
    if not isinstance(state, PaymentState):
        raise TypeError("Expected PaymentState")
    progress = {}
    for schedule in state.schedules:
        if not isinstance(schedule, PaymentSchedule):
            raise TypeError("Expected PaymentSchedule")
        if schedule.obligation_id in progress:
            raise ValueError("Duplicate payment obligation")
        progress[schedule.obligation_id] = _Progress(schedule, schedule.obligation.amount)
    if any(item.parent_obligation_id in progress for item in state.schedules):
        raise ValueError("Cannot also schedule the original obligation")
    seen = set()
    for record in state.records:
        if not isinstance(record, PaymentRecord):
            raise TypeError("Expected PaymentRecord")
        if record.record_id in seen:
            raise ValueError("Duplicate payment record ID")
        seen.add(record.record_id)
        if record.obligation_id not in progress:
            raise KeyError("Unknown payment obligation")
        if as_of is None or _compare_same_precision(record.occurred_at, as_of, label="payment") <= 0:
            progress[record.obligation_id].apply(record)
    return progress


def validate_payment_state(state: PaymentState) -> None:
    _replay(state)
