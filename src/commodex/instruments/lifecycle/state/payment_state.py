"""Derive aggregate payment progress from reconciled invoices and confirmations."""

from dataclasses import replace

from ..payments.types import PaymentState as Payments
from .enums import PaymentState


def payment_state(payments: Payments):
    report = payments.reconcile()
    return dict(
        payment=_progress(payments, report),
        pending_payment_ids=frozenset(b.obligation_id for b in report.open_obligations),
        resolved_payment_ids=frozenset(b.obligation_id for b in report.balances if b.is_complete),
        overdue_payment_ids=frozenset(b.obligation_id for b in report.open_obligations if b.overdue),
    )


def _progress(payments, report) -> PaymentState:
    if not report.balances:
        return PaymentState.NOT_APPLICABLE
    if report.is_complete:
        return PaymentState.PAID
    if any(b.overdue for b in report.open_obligations):
        return PaymentState.OVERDUE
    if any(b.net_confirmed for b in report.balances):
        return PaymentState.PARTIAL
    if any(r.kind.value.endswith("_due") for r in payments.records):
        return PaymentState.DUE
    return PaymentState.PENDING


def project_payment(state, data):
    """Apply one reconciled balance, including debits that reopen a paid invoice."""
    if state.record != "active" or state.payment == "not_applicable":
        raise ValueError("Payments are not active for this instrument")
    oid = data["obligation_id"]
    known = frozenset(data["payment_obligation_ids"])
    if oid not in known:
        raise ValueError("Payment is outside its schedule")
    resolved = state.resolved_payment_ids - {oid}
    if data["payment_complete"] is True:
        resolved = resolved | {oid}
    pending = (state.pending_payment_ids | known) - resolved
    overdue = state.overdue_payment_ids - {oid}
    if data["payment_overdue"]:
        overdue = overdue | {oid}
    if not pending:
        target = PaymentState.PAID
    elif overdue:
        target = PaymentState.OVERDUE
    elif resolved or data["net_confirmed"] or state.payment in ("partial", "paid"):
        target = PaymentState.PARTIAL
    elif data["payment_event_kind"].endswith("_due"):
        target = PaymentState.DUE
    else:
        target = state.payment
    return replace(state, payment=target, pending_payment_ids=pending,
                   resolved_payment_ids=resolved, overdue_payment_ids=overdue)
