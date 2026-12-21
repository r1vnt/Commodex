"""Reconciliation of external payment events against expected obligations across all twelve classifications."""

from __future__ import annotations

from .. import exceptions as errors

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..identifiers import CashFlowId, CurrencyCode, InvoiceId, ObligationId, PaymentId
from ..money import _exact_decimal
from .allocation import (
    AllocationResult,
    ExplicitAllocationInstruction,
    ObligationSettlementPosition,
    PaymentExcessCredit,
    SettlementObligation,
    allocate_settlement_payments,
)
from .enums import AllocationStrategy, PaymentEventKind, ReconciliationClassification
from .events import RecognisedAdjustment, SettlementPaymentEvent

__all__ = (
    "ReconciliationTolerance",
    "ReconciliationRecord",
    "ReconciliationReport",
    "reconcile_settlements",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ReconciliationTolerance:
    """Optional user-configured matching tolerances for amount and value-date reconciliation."""

    amount_tolerance: Decimal = _ZERO
    date_tolerance_days: int = 0

    def __post_init__(self) -> None:
        at = _exact_decimal(self.amount_tolerance, "amount_tolerance")
        if at < _ZERO:
            raise errors.PaymentReconciliationError("amount_tolerance must be >= 0")
        if not isinstance(self.date_tolerance_days, int) or isinstance(self.date_tolerance_days, bool) or self.date_tolerance_days < 0:
            raise errors.PaymentReconciliationError("date_tolerance_days must be an integer >= 0")
        object.__setattr__(self, "amount_tolerance", at)


@dataclass(frozen=True, slots=True, kw_only=True)
class ReconciliationRecord:
    """Per-payment-event reconciliation verdict preserving source system and external transaction ID."""

    event_id: str
    payment_id: PaymentId
    event_kind: PaymentEventKind
    source_system: str
    external_transaction_id: str | None
    primary_classification: ReconciliationClassification
    classifications: frozenset[ReconciliationClassification]
    matched_obligation_key: str | None = None
    matched_cashflow_id: CashFlowId | None = None
    matched_invoice_id: InvoiceId | None = None
    matched_obligation_id: ObligationId | None = None
    expected_amount: Decimal | None = None
    received_amount: Decimal = _ZERO
    amount_variance: Decimal | None = None
    expected_currency: CurrencyCode | None = None
    received_currency: CurrencyCode | None = None
    expected_date: date | None = None
    received_date: date | None = None
    notes: str | None = None


@dataclass(frozen=True, kw_only=True)
class ReconciliationReport:
    """Complete settlement reconciliation output preserving positions, exceptions, and excess credits."""

    as_of_date: date
    records: tuple[ReconciliationRecord, ...]
    obligation_positions: Mapping[str, ObligationSettlementPosition]
    excess_credits: tuple[PaymentExcessCredit, ...]
    allocation_result: AllocationResult

    def records_with(self, classification: ReconciliationClassification | str) -> tuple[ReconciliationRecord, ...]:
        c = (
            classification
            if isinstance(classification, ReconciliationClassification)
            else ReconciliationClassification(str(classification))
        )
        return tuple(r for r in self.records if c in r.classifications)

    @property
    def overdue_unpaid_obligations(self) -> tuple[ObligationSettlementPosition, ...]:
        """Obligations past due date that remain unpaid or partially paid (never auto-marked paid)."""
        return tuple(
            pos
            for pos in self.obligation_positions.values()
            if pos.due_status.value == "overdue" and pos.outstanding_amount > _ZERO
        )


def _find_target_obligation(
    event: SettlementPaymentEvent,
    obligations: Sequence[SettlementObligation],
) -> SettlementObligation | None:
    if event.target_cashflow_id is not None:
        for ob in obligations:
            if ob.cashflow_id == event.target_cashflow_id or ob.obligation_key == str(event.target_cashflow_id):
                return ob
    if event.target_invoice_id is not None:
        for ob in obligations:
            if ob.invoice_id == event.target_invoice_id or ob.obligation_key == str(event.target_invoice_id):
                return ob
    if event.target_obligation_id is not None:
        for ob in obligations:
            if ob.obligation_id == event.target_obligation_id or ob.obligation_key == str(event.target_obligation_id):
                return ob
    return None


def reconcile_settlements(
    obligations: Sequence[SettlementObligation],
    events: Sequence[SettlementPaymentEvent],
    *,
    as_of_date: date,
    allocation_strategy: AllocationStrategy = AllocationStrategy.SPECIFIC_CASHFLOW,
    adjustments: Sequence[RecognisedAdjustment] = (),
    explicit_instructions: Sequence[ExplicitAllocationInstruction] = (),
    tolerance: ReconciliationTolerance = ReconciliationTolerance(),
) -> ReconciliationReport:
    """Reconcile external payment events against contractual obligations across all 12 classifications.

    - Deduplicates repeated external transaction IDs / fingerprints and classifies repeats as ``DUPLICATE``
      without double-allocating them against obligations.
    - Preserves ``source_system`` and ``external_transaction_id`` on every record.
    - Never marks an obligation as settled solely because ``as_of_date > due_date``.
    """
    if not isinstance(tolerance, ReconciliationTolerance):
        raise TypeError(f"Expected ReconciliationTolerance, got {type(tolerance).__name__}")

    # 1. Detect duplicate external payment events before allocation so duplicates never double-credit!
    seen_ext_tx: set[tuple[str, str, PaymentEventKind]] = set()
    seen_fingerprints: set[tuple[PaymentId, PaymentEventKind, Decimal, CurrencyCode, date | None]] = set()
    duplicate_event_ids: set[str] = set()
    non_duplicate_events: list[SettlementPaymentEvent] = []

    for ev in events:
        is_dup = False
        if ev.external_transaction_id is not None:
            ext_key = (ev.source_system, ev.external_transaction_id, ev.kind)
            if ext_key in seen_ext_tx:
                is_dup = True
            else:
                seen_ext_tx.add(ext_key)
        fp = (ev.payment_id, ev.kind, ev.amount, ev.currency, ev.value_date)
        if not is_dup:
            if fp in seen_fingerprints:
                is_dup = True
            else:
                seen_fingerprints.add(fp)

        if is_dup:
            duplicate_event_ids.add(ev.event_id)
        else:
            non_duplicate_events.append(ev)

    # 2. Run partial allocation on non-duplicate events
    alloc_res = allocate_settlement_payments(
        obligations,
        non_duplicate_events,
        strategy=allocation_strategy,
        as_of_date=as_of_date,
        adjustments=adjustments,
        explicit_instructions=explicit_instructions,
    )

    # Map event_id -> allocation targets created
    allocs_by_event: dict[str, list[str]] = {}
    for a in alloc_res.allocations:
        allocs_by_event.setdefault(a.event_id, []).append(a.target_obligation_key)

    # 3. Classify every incoming payment event
    records: list[ReconciliationRecord] = []
    for ev in events:
        if ev.event_id in duplicate_event_ids:
            records.append(
                ReconciliationRecord(
                    event_id=ev.event_id,
                    payment_id=ev.payment_id,
                    event_kind=ev.kind,
                    source_system=ev.source_system,
                    external_transaction_id=ev.external_transaction_id,
                    primary_classification=ReconciliationClassification.DUPLICATE,
                    classifications=frozenset({ReconciliationClassification.DUPLICATE}),
                    received_amount=ev.amount,
                    received_currency=ev.currency,
                    received_date=ev.value_date,
                    notes="Duplicate payment event ignored during balance allocation",
                )
            )
            continue

        target = _find_target_obligation(ev, obligations)
        if target is None and ev.event_id in allocs_by_event:
            first_key = allocs_by_event[ev.event_id][0]
            target = next((ob for ob in obligations if ob.obligation_key == first_key), None)

        flags: set[ReconciliationClassification] = set()

        if ev.kind is PaymentEventKind.PAYMENT_DISPUTED:
            flags.add(ReconciliationClassification.DISPUTED)
            records.append(
                ReconciliationRecord(
                    event_id=ev.event_id,
                    payment_id=ev.payment_id,
                    event_kind=ev.kind,
                    source_system=ev.source_system,
                    external_transaction_id=ev.external_transaction_id,
                    primary_classification=ReconciliationClassification.DISPUTED,
                    classifications=frozenset(flags),
                    matched_obligation_key=target.obligation_key if target else None,
                    matched_cashflow_id=target.cashflow_id if target else None,
                    matched_invoice_id=target.invoice_id if target else None,
                    matched_obligation_id=target.obligation_id if target else None,
                    expected_amount=target.due_amount if target else None,
                    received_amount=ev.amount,
                    expected_currency=target.currency if target else None,
                    received_currency=ev.currency,
                    expected_date=target.due_date if target else None,
                    received_date=ev.value_date,
                    notes=ev.reason or "Payment disputed",
                )
            )
            continue

        if ev.kind.is_reversal_or_return:
            flags.add(ReconciliationClassification.REVERSED)
            records.append(
                ReconciliationRecord(
                    event_id=ev.event_id,
                    payment_id=ev.payment_id,
                    event_kind=ev.kind,
                    source_system=ev.source_system,
                    external_transaction_id=ev.external_transaction_id,
                    primary_classification=ReconciliationClassification.REVERSED,
                    classifications=frozenset(flags),
                    matched_obligation_key=target.obligation_key if target else None,
                    matched_cashflow_id=target.cashflow_id if target else None,
                    matched_invoice_id=target.invoice_id if target else None,
                    matched_obligation_id=target.obligation_id if target else None,
                    expected_amount=target.due_amount if target else None,
                    received_amount=ev.amount,
                    expected_currency=target.currency if target else None,
                    received_currency=ev.currency,
                    expected_date=target.due_date if target else None,
                    received_date=ev.value_date,
                    notes=ev.reason or f"Payment {ev.kind.value}",
                )
            )
            continue

        if target is None:
            records.append(
                ReconciliationRecord(
                    event_id=ev.event_id,
                    payment_id=ev.payment_id,
                    event_kind=ev.kind,
                    source_system=ev.source_system,
                    external_transaction_id=ev.external_transaction_id,
                    primary_classification=ReconciliationClassification.UNMATCHED,
                    classifications=frozenset({ReconciliationClassification.UNMATCHED}),
                    received_amount=ev.amount,
                    received_currency=ev.currency,
                    received_date=ev.value_date,
                    notes="No matching contractual obligation found",
                )
            )
            continue

        pos = alloc_res.positions[target.obligation_key]

        # Check currency mismatch
        if ev.currency != target.currency:
            flags.add(ReconciliationClassification.CURRENCY_MISMATCH)

        # Check counterparty mismatch
        if (
            ev.payer.party_id != target.payer.party_id
            or ev.receiver.party_id != target.receiver.party_id
        ):
            flags.add(ReconciliationClassification.COUNTERPARTY_MISMATCH)

        # Check date mismatch
        if ev.value_date is not None and target.due_date is not None:
            day_diff = abs((ev.value_date - target.due_date).days)
            if day_diff > tolerance.date_tolerance_days:
                flags.add(ReconciliationClassification.DATE_MISMATCH)

        # Check amount / overpaid / underpaid / partial / full match (only meaningful when currencies match)
        variance: Decimal | None = None
        if ReconciliationClassification.CURRENCY_MISMATCH not in flags:
            variance = ev.amount - pos.effective_due_amount
            if ev.kind.is_executed_receipt:
                if pos.is_overpaid or variance > tolerance.amount_tolerance:
                    flags.add(ReconciliationClassification.OVERPAID)
                    if abs(variance) > tolerance.amount_tolerance:
                        flags.add(ReconciliationClassification.AMOUNT_MISMATCH)
                elif ev.kind is PaymentEventKind.PARTIAL_PAYMENT:
                    if pos.outstanding_amount > tolerance.amount_tolerance:
                        flags.add(ReconciliationClassification.PARTIALLY_MATCHED)
                        flags.add(ReconciliationClassification.UNDERPAID)
                    else:
                        flags.add(ReconciliationClassification.FULLY_MATCHED)
                elif abs(variance) <= tolerance.amount_tolerance and pos.outstanding_amount <= tolerance.amount_tolerance:
                    flags.add(ReconciliationClassification.FULLY_MATCHED)
                elif variance < -tolerance.amount_tolerance:
                    flags.add(ReconciliationClassification.UNDERPAID)
                    flags.add(ReconciliationClassification.AMOUNT_MISMATCH)
                    if pos.net_allocated > _ZERO and pos.outstanding_amount > _ZERO:
                        flags.add(ReconciliationClassification.PARTIALLY_MATCHED)
            else:
                # Non-executed event (instructed/initiated/failed/rejected/cancelled)
                if abs(variance) > tolerance.amount_tolerance:
                    flags.add(ReconciliationClassification.AMOUNT_MISMATCH)

        # Select deterministic primary classification by priority
        priority_order = (
            ReconciliationClassification.CURRENCY_MISMATCH,
            ReconciliationClassification.COUNTERPARTY_MISMATCH,
            ReconciliationClassification.OVERPAID,
            ReconciliationClassification.UNDERPAID,
            ReconciliationClassification.AMOUNT_MISMATCH,
            ReconciliationClassification.PARTIALLY_MATCHED,
            ReconciliationClassification.DATE_MISMATCH,
            ReconciliationClassification.FULLY_MATCHED,
        )
        primary = ReconciliationClassification.UNMATCHED
        for candidate in priority_order:
            if candidate in flags:
                primary = candidate
                break

        if not flags:
            flags.add(ReconciliationClassification.UNMATCHED)

        records.append(
            ReconciliationRecord(
                event_id=ev.event_id,
                payment_id=ev.payment_id,
                event_kind=ev.kind,
                source_system=ev.source_system,
                external_transaction_id=ev.external_transaction_id,
                primary_classification=primary,
                classifications=frozenset(flags),
                matched_obligation_key=target.obligation_key,
                matched_cashflow_id=target.cashflow_id,
                matched_invoice_id=target.invoice_id,
                matched_obligation_id=target.obligation_id,
                expected_amount=pos.effective_due_amount,
                received_amount=ev.amount,
                amount_variance=variance,
                expected_currency=target.currency,
                received_currency=ev.currency,
                expected_date=target.due_date,
                received_date=ev.value_date,
                notes=ev.reason,
            )
        )

    return ReconciliationReport(
        as_of_date=as_of_date,
        records=tuple(records),
        obligation_positions=alloc_res.positions,
        excess_credits=alloc_res.excess_credits,
        allocation_result=alloc_res,
    )
