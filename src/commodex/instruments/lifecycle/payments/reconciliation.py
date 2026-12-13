"""Outstanding payment and invoicing work, independent of physical delivery status."""

from dataclasses import dataclass
from decimal import Decimal

from ..types import TemporalPoint, _compare_same_precision, _temporal_point
from .payment_schedule import _record
from .types import PaymentEventKind, PaymentState
from .validation import _replay


@dataclass(frozen=True, slots=True)
class PaymentBalance:
    obligation_id: str
    currency: str
    due_at: TemporalPoint
    amount_due: Decimal
    net_confirmed: Decimal
    invoice_pending: bool
    true_up_pending: bool
    failed: bool
    overdue: bool

    @property
    def outstanding(self):
        return max(Decimal(0), self.amount_due - self.net_confirmed)

    @property
    def refund_due(self):
        return max(Decimal(0), self.net_confirmed - self.amount_due)

    @property
    def is_complete(self):
        return self.amount_due == self.net_confirmed and not (self.invoice_pending or self.true_up_pending)


@dataclass(frozen=True, slots=True)
class PaymentReconciliationReport:
    balances: tuple[PaymentBalance, ...]

    @property
    def open_obligations(self):
        return tuple(b for b in self.balances if not b.is_complete)

    @property
    def is_complete(self):
        return bool(self.balances) and not self.open_obligations

    def balance(self, obligation_id):
        for item in self.balances:
            if item.obligation_id == obligation_id:
                return item
        raise KeyError(obligation_id)


def reconcile_payments(state: PaymentState, *, as_of=None) -> PaymentReconciliationReport:
    """Use the given cutoff or each obligation's latest event, never the host clock."""
    cutoff = _temporal_point(as_of, "as_of")
    balances = []
    for key, current in _replay(state, cutoff).items():
        schedule = current.schedule
        at = cutoff or (current.last.occurred_at if current.last else None)
        late = at is not None and _compare_same_precision(at, schedule.due_at, label="due") > 0
        balances.append(PaymentBalance(
            obligation_id=key, currency=schedule.obligation.currency, due_at=schedule.due_at,
            amount_due=current.invoiced, net_confirmed=current.received,
            invoice_pending=current.provisional or (schedule.invoice_required and current.invoice is None),
            true_up_pending=current.needs_true_up, failed=current.failed and current.balance > 0,
            overdue=late and current.balance > 0,
        ))
    return PaymentReconciliationReport(tuple(balances))


def record_final_true_up(state, *, obligation_id, occurred_at, **evidence):
    """Record the signed residual. A negative difference calls for a refund."""
    balance = state.reconcile(as_of=occurred_at).balance(obligation_id)
    return _record(state, PaymentEventKind.FINAL_TRUE_UP, obligation_id=obligation_id,
                   occurred_at=occurred_at, amount=balance.amount_due - balance.net_confirmed,
                   **evidence)
