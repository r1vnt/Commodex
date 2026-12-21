"""Multi-dimensional cashflow state and derived due-status logic.

Separates calculation, obligation, invoice, payment, record, and derived due statuses so a single
cashflow can simultaneously be, for example, ``DETERMINED``, ``ACTIVE``, ``FINAL`` (invoiced),
``PARTIALLY_PAID``, ``ORIGINAL``, and derived ``OVERDUE``.
"""

from __future__ import annotations

from . import exceptions as errors

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from ...core.calendar.types import UTCTimestamp
from .enums import (
    AmountCertainty,
    CalculationStatus,
    CashFlowStatus,
    DueStatus,
    InvoiceStatus,
    ObligationStatus,
    PaymentStatus,
    RecordStatus,
)
from .money import _exact_decimal

__all__ = (
    "CashFlowStatus",
    "CalculationStatus",
    "ObligationStatus",
    "InvoiceStatus",
    "PaymentStatus",
    "DueStatus",
    "RecordStatus",
    "CashFlowState",
    "TERMINAL_STATUSES",
    "ACTIVE_STATUSES",
    "PAYABLE_STATUSES",
    "is_terminal_status",
    "is_active_status",
    "is_payable_status",
    "is_settled_status",
    "derive_due_status",
    "default_state_for",
)

TERMINAL_STATUSES = frozenset(
    {
        CashFlowStatus.SETTLED,
        CashFlowStatus.REVERSED,
        CashFlowStatus.CANCELLED,
        CashFlowStatus.SUPERSEDED,
    }
)

PAYABLE_STATUSES = frozenset(
    {
        CashFlowStatus.PROVISIONAL,
        CashFlowStatus.CONFIRMED,
        CashFlowStatus.INVOICED,
        CashFlowStatus.SCHEDULED,
        CashFlowStatus.PARTIALLY_SETTLED,
    }
)

ACTIVE_STATUSES = frozenset(CashFlowStatus) - TERMINAL_STATUSES


def is_terminal_status(status: CashFlowStatus) -> bool:
    return status in TERMINAL_STATUSES


def is_active_status(status: CashFlowStatus) -> bool:
    return status in ACTIVE_STATUSES


def is_payable_status(status: CashFlowStatus) -> bool:
    return status in PAYABLE_STATUSES


def is_settled_status(status: CashFlowStatus) -> bool:
    return status is CashFlowStatus.SETTLED


def _normalize_temporal(value: date | datetime | UTCTimestamp, name: str) -> date | datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    if type(value) is date:
        return value
    raise TypeError(f"{name} must be a datetime.date or timezone-aware datetime (got {type(value).__name__})")


def derive_due_status(
    *,
    evaluation_at: date | datetime | UTCTimestamp,
    payment_deadline: date | datetime | UTCTimestamp | None,
    outstanding_amount: Decimal | int | str | None = None,
    obligation_status: ObligationStatus = ObligationStatus.ACTIVE,
    payment_status: PaymentStatus = PaymentStatus.UNPAID,
) -> DueStatus:
    """Derive :class:`DueStatus` from evaluation time, payment deadline, and outstanding amount.

    - Returns ``NOT_APPLICABLE`` if cancelled/extinguished, fully paid, zero outstanding, or no deadline.
    - Compares UTC instants when both ``evaluation_at`` and ``payment_deadline`` are datetimes, or
      calendar dates when either is a ``datetime.date``.
    """
    eval_norm = _normalize_temporal(evaluation_at, "evaluation_at")
    obl = (
        obligation_status
        if isinstance(obligation_status, ObligationStatus)
        else ObligationStatus(str(obligation_status))
    )
    pay = payment_status if isinstance(payment_status, PaymentStatus) else PaymentStatus(str(payment_status))

    if obl in (ObligationStatus.CANCELLED, ObligationStatus.EXTINGUISHED) or pay is PaymentStatus.PAID:
        return DueStatus.NOT_APPLICABLE

    if outstanding_amount is not None:
        out = _exact_decimal(outstanding_amount, "outstanding_amount")
        if out < Decimal("0"):
            raise errors.InvalidCashFlowAmountError(f"outstanding_amount must be >= 0 (got {out})")
        if out == Decimal("0"):
            return DueStatus.NOT_APPLICABLE

    if payment_deadline is None:
        return DueStatus.NOT_APPLICABLE

    deadline_norm = _normalize_temporal(payment_deadline, "payment_deadline")
    if isinstance(eval_norm, datetime) and isinstance(deadline_norm, datetime):
        if eval_norm < deadline_norm:
            return DueStatus.NOT_YET_DUE
        if eval_norm == deadline_norm:
            return DueStatus.DUE
        return DueStatus.OVERDUE

    eval_day = eval_norm.date() if isinstance(eval_norm, datetime) else eval_norm
    deadline_day = deadline_norm.date() if isinstance(deadline_norm, datetime) else deadline_norm
    if eval_day < deadline_day:
        return DueStatus.NOT_YET_DUE
    if eval_day == deadline_day:
        return DueStatus.DUE
    return DueStatus.OVERDUE


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowState:
    """Independent orthogonal state dimensions for a contractual cashflow.

    Due status is intentionally NOT stored as a static field; derive it via :meth:`due_status`
    from the evaluation timestamp, payment deadline, and outstanding amount.
    """

    calculation_status: CalculationStatus = CalculationStatus.DETERMINED
    obligation_status: ObligationStatus = ObligationStatus.ACTIVE
    invoice_status: InvoiceStatus = InvoiceStatus.UNINVOICED
    payment_status: PaymentStatus = PaymentStatus.UNPAID
    record_status: RecordStatus = RecordStatus.ORIGINAL

    def __post_init__(self) -> None:
        try:
            calc = CalculationStatus(self.calculation_status)
            obl = ObligationStatus(self.obligation_status)
            inv = InvoiceStatus(self.invoice_status)
            pay = PaymentStatus(self.payment_status)
            rec = RecordStatus(self.record_status)
        except ValueError as exc:
            raise errors.InvalidCashFlowStatusError(str(exc)) from exc

        if pay is PaymentStatus.PAID and calc is CalculationStatus.UNRESOLVED:
            raise errors.InvalidCashFlowStatusError("A cashflow cannot simultaneously be payment_status=PAID and calculation_status=UNRESOLVED")

        object.__setattr__(self, "calculation_status", calc)
        object.__setattr__(self, "obligation_status", obl)
        object.__setattr__(self, "invoice_status", inv)
        object.__setattr__(self, "payment_status", pay)
        object.__setattr__(self, "record_status", rec)

    def due_status(
        self,
        *,
        evaluation_at: date | datetime | UTCTimestamp,
        payment_deadline: date | datetime | UTCTimestamp | None,
        outstanding_amount: Decimal | int | str | None = None,
    ) -> DueStatus:
        """Derive :class:`DueStatus` at ``evaluation_at`` given ``payment_deadline`` and ``outstanding_amount``."""
        return derive_due_status(
            evaluation_at=evaluation_at,
            payment_deadline=payment_deadline,
            outstanding_amount=outstanding_amount,
            obligation_status=self.obligation_status,
            payment_status=self.payment_status,
        )

    @property
    def is_determined(self) -> bool:
        return self.calculation_status is CalculationStatus.DETERMINED

    @property
    def is_invoiced(self) -> bool:
        return self.invoice_status in (InvoiceStatus.PROVISIONAL, InvoiceStatus.FINAL, InvoiceStatus.DISPUTED)

    @property
    def is_disputed(self) -> bool:
        return self.invoice_status is InvoiceStatus.DISPUTED

    @property
    def is_settled(self) -> bool:
        return self.payment_status is PaymentStatus.PAID

    @property
    def is_partially_settled(self) -> bool:
        return self.payment_status is PaymentStatus.PARTIALLY_PAID

    @property
    def is_superseded(self) -> bool:
        return self.record_status is RecordStatus.SUPERSEDED

    @property
    def is_active_obligation(self) -> bool:
        return self.obligation_status is ObligationStatus.ACTIVE and self.record_status is not RecordStatus.SUPERSEDED

    def _transition(self, **changes):
        try:
            return replace(self, **changes)
        except errors.InvalidCashFlowStatusError as exc:
            raise errors.InvalidStateTransitionError(str(exc), context=changes) from exc

    def with_calculation(self, status: CalculationStatus) -> CashFlowState:
        return self._transition(calculation_status=status)

    def with_obligation(self, status: ObligationStatus) -> CashFlowState:
        return self._transition(obligation_status=status)

    def with_invoice(self, status: InvoiceStatus) -> CashFlowState:
        return self._transition(invoice_status=status)

    def with_payment(self, status: PaymentStatus) -> CashFlowState:
        return self._transition(payment_status=status)

    def with_record(self, status: RecordStatus) -> CashFlowState:
        return self._transition(record_status=status)


def default_state_for(status: CashFlowStatus, certainty: AmountCertainty) -> CashFlowState:
    """Derive a sensible default multi-dimensional :class:`CashFlowState` from summary status and amount certainty."""
    calc_map = {
        AmountCertainty.KNOWN: CalculationStatus.DETERMINED,
        AmountCertainty.ZERO: CalculationStatus.DETERMINED,
        AmountCertainty.PROVISIONAL: CalculationStatus.ESTIMATED,
        AmountCertainty.ESTIMATED: CalculationStatus.ESTIMATED,
        AmountCertainty.PROJECTED: CalculationStatus.PROJECTED,
        AmountCertainty.SCENARIO: CalculationStatus.PROJECTED,
        AmountCertainty.PARTIAL: CalculationStatus.PARTIAL,
        AmountCertainty.FORMULA: CalculationStatus.UNRESOLVED,
        AmountCertainty.CONDITIONAL: CalculationStatus.UNRESOLVED,
        AmountCertainty.CONTINGENT: CalculationStatus.UNRESOLVED,
        AmountCertainty.UNRESOLVED: CalculationStatus.UNRESOLVED,
    }
    calc = calc_map.get(certainty, CalculationStatus.UNRESOLVED)
    if status is CashFlowStatus.UNRESOLVED:
        calc = CalculationStatus.UNRESOLVED

    obl = ObligationStatus.ACTIVE
    if certainty in (AmountCertainty.CONDITIONAL, AmountCertainty.CONTINGENT):
        obl = ObligationStatus.CONDITIONAL
    if status is CashFlowStatus.CANCELLED:
        obl = ObligationStatus.CANCELLED
    elif status is CashFlowStatus.SETTLED:
        obl = ObligationStatus.EXTINGUISHED

    inv = InvoiceStatus.UNINVOICED
    if status is CashFlowStatus.PROVISIONAL:
        inv = InvoiceStatus.PROVISIONAL
    elif status is CashFlowStatus.INVOICED:
        inv = InvoiceStatus.FINAL

    pay = PaymentStatus.UNPAID
    if status is CashFlowStatus.PARTIALLY_SETTLED:
        pay = PaymentStatus.PARTIALLY_PAID
    elif status is CashFlowStatus.SETTLED:
        pay = PaymentStatus.PAID
    elif status is CashFlowStatus.FAILED:
        pay = PaymentStatus.FAILED
    elif status is CashFlowStatus.REVERSED:
        pay = PaymentStatus.REVERSED

    rec = RecordStatus.SUPERSEDED if status is CashFlowStatus.SUPERSEDED else RecordStatus.ORIGINAL

    return CashFlowState(
        calculation_status=calc,
        obligation_status=obl,
        invoice_status=inv,
        payment_status=pay,
        record_status=rec,
    )
