"""Partial settlement tracking and six-strategy monetary payment allocation without hiding overpayments."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...specifications.identifiers import _text
from ..base import CashFlow
from ..enums import DueStatus, PaymentStatus
from ..identifiers import CashFlowId, CurrencyCode, InvoiceId, ObligationId, PaymentId
from ..invoicing.models import Invoice
from ..money import _exact_decimal
from ..references import PartyReference
from ..status import derive_due_status
from .enums import AllocationStrategy, PaymentEventKind
from .events import RecognisedAdjustment, SettlementPaymentEvent

__all__ = (
    "SettlementObligation",
    "ExplicitAllocationInstruction",
    "SettlementAllocationEntry",
    "ObligationSettlementPosition",
    "PaymentExcessCredit",
    "AllocationResult",
    "allocate_settlement_payments",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementObligation:
    """Due monetary obligation tracked for partial settlement and reconciliation."""

    obligation_key: str
    currency: CurrencyCode
    due_amount: Decimal
    due_date: date | None
    payer: PartyReference
    receiver: PartyReference
    cashflow_id: CashFlowId | None = None
    invoice_id: InvoiceId | None = None
    obligation_id: ObligationId | None = None
    priority_rank: int = 100
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "obligation_key", _text(self.obligation_key, "obligation_key"))
        curr = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        amt = _exact_decimal(self.due_amount, "due_amount")
        if amt < _ZERO:
            raise ValueError(f"SettlementObligation.due_amount must be >= 0 (got {amt})")
        if self.due_date is not None and type(self.due_date) is not date:
            raise TypeError("due_date must be a datetime.date or None")
        if not isinstance(self.priority_rank, int) or isinstance(self.priority_rank, bool):
            raise TypeError("priority_rank must be an int")
        object.__setattr__(self, "currency", curr)
        object.__setattr__(self, "due_amount", amt)
        if self.cashflow_id is not None and not isinstance(self.cashflow_id, CashFlowId):
            object.__setattr__(self, "cashflow_id", CashFlowId(str(self.cashflow_id)))
        if self.invoice_id is not None and not isinstance(self.invoice_id, InvoiceId):
            object.__setattr__(self, "invoice_id", InvoiceId(str(self.invoice_id)))
        if self.obligation_id is not None and not isinstance(self.obligation_id, ObligationId):
            object.__setattr__(self, "obligation_id", ObligationId(str(self.obligation_id)))

    @classmethod
    def from_cashflow(
        cls,
        cashflow: CashFlow,
        *,
        priority_rank: int = 100,
    ) -> SettlementObligation:
        if not isinstance(cashflow, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
        if not cashflow.amount.has_value or cashflow.amount.value is None:
            raise ValueError(f"CashFlow {cashflow.cashflow_id} has no resolved amount for settlement")
        if cashflow.payer is None or cashflow.receiver is None:
            raise ValueError(f"CashFlow {cashflow.cashflow_id} requires explicit payer and receiver")
        inv_id = cashflow.metadata.invoice_reference.invoice_id if cashflow.metadata.invoice_reference else None
        return cls(
            obligation_key=str(cashflow.cashflow_id),
            currency=cashflow.currency,
            due_amount=cashflow.amount.value,
            due_date=cashflow.effective_payment_date,
            payer=cashflow.payer,
            receiver=cashflow.receiver,
            cashflow_id=cashflow.cashflow_id,
            invoice_id=inv_id,
            obligation_id=cashflow.obligation_id,
            priority_rank=priority_rank,
            description=cashflow.cashflow_type.value,
        )

    @classmethod
    def from_invoice(
        cls,
        invoice: Invoice,
        *,
        priority_rank: int = 100,
    ) -> SettlementObligation:
        if not isinstance(invoice, Invoice):
            raise TypeError(f"Expected Invoice, got {type(invoice).__name__}")
        net = invoice.net_payable_amount
        if net < _ZERO:
            raise ValueError(f"Invoice {invoice.invoice_id} has negative net payable ({net}); apply as adjustment/credit")
        oid = invoice.referenced_obligation_ids[0] if len(invoice.referenced_obligation_ids) == 1 else None
        return cls(
            obligation_key=str(invoice.invoice_id),
            currency=invoice.currency,
            due_amount=net,
            due_date=invoice.due_date,
            payer=invoice.buyer,
            receiver=invoice.seller,
            invoice_id=invoice.invoice_id,
            obligation_id=oid,
            priority_rank=priority_rank,
            description=invoice.invoice_type.value,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ExplicitAllocationInstruction:
    """User-supplied explicit allocation mapping a payment event to a specific obligation key."""

    event_id: str
    target_obligation_key: str
    allocated_amount: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _text(self.event_id, "event_id"))
        object.__setattr__(self, "target_obligation_key", _text(self.target_obligation_key, "target_obligation_key"))
        amt = _exact_decimal(self.allocated_amount, "allocated_amount")
        if amt <= _ZERO:
            raise ValueError(f"allocated_amount must be > 0, got {amt}")
        object.__setattr__(self, "allocated_amount", amt)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementAllocationEntry:
    """Single signed allocation movement (positive for confirmed receipt, negative for reversal/return)."""

    allocation_id: str
    event_id: str
    payment_id: PaymentId
    target_obligation_key: str
    signed_amount: Decimal
    currency: CurrencyCode
    strategy: AllocationStrategy
    source_system: str
    external_transaction_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ObligationSettlementPosition:
    """Reconciled settlement position for one obligation preserving negative outstanding balances on overpayment."""

    obligation_key: str
    currency: CurrencyCode
    original_due_amount: Decimal
    recognised_adjustments: Decimal
    effective_due_amount: Decimal
    confirmed_allocated: Decimal
    reversed_or_returned: Decimal
    net_allocated: Decimal
    outstanding_amount: Decimal
    excess_credit_amount: Decimal
    payment_status: PaymentStatus
    due_status: DueStatus
    due_date: date | None
    cashflow_id: CashFlowId | None = None
    invoice_id: InvoiceId | None = None
    obligation_id: ObligationId | None = None
    allocation_ids: tuple[str, ...] = ()

    @property
    def is_overpaid(self) -> bool:
        return self.excess_credit_amount > _ZERO

    @property
    def is_fully_settled(self) -> bool:
        return self.outstanding_amount <= _ZERO and self.payment_status is PaymentStatus.PAID


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentExcessCredit:
    """Explicit unallocated excess credit retained on a confirmed payment rather than silently discarded."""

    event_id: str
    payment_id: PaymentId
    currency: CurrencyCode
    unallocated_amount: Decimal
    source_system: str
    external_transaction_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class AllocationResult:
    """Complete output of partial settlement allocation across obligations and payment events."""

    strategy: AllocationStrategy
    as_of_date: date
    allocations: tuple[SettlementAllocationEntry, ...]
    positions: Mapping[str, ObligationSettlementPosition]
    excess_credits: tuple[PaymentExcessCredit, ...]


def _eligible_obligations_for_event(
    event: SettlementPaymentEvent,
    obligations: Sequence[SettlementObligation],
) -> list[SettlementObligation]:
    return [
        ob
        for ob in obligations
        if ob.currency == event.currency
        and ob.payer.party_id == event.payer.party_id
        and ob.receiver.party_id == event.receiver.party_id
    ]


def allocate_settlement_payments(
    obligations: Sequence[SettlementObligation],
    events: Sequence[SettlementPaymentEvent],
    *,
    strategy: AllocationStrategy,
    as_of_date: date,
    adjustments: Sequence[RecognisedAdjustment] = (),
    explicit_instructions: Sequence[ExplicitAllocationInstruction] = (),
) -> AllocationResult:
    """Allocate confirmed payment events and reversals against due obligations.

    - Only confirmed receipt events (``PAYMENT_CONFIRMED``, ``PARTIAL_PAYMENT``, ``PAYMENT_CORRECTED``)
      and reversals/returns (``PAYMENT_REVERSED``, ``PAYMENT_RETURNED``) move allocated balances.
    - Passing ``as_of_date > due_date`` NEVER marks an unpaid obligation as ``PAID``; it remains
      ``PaymentStatus.UNPAID`` with ``DueStatus.OVERDUE``.
    - Overpayments are surfaced explicitly via negative ``outstanding_amount`` AND positive
      ``excess_credit_amount`` / ``excess_credits`` — never hidden by flooring at zero.
    """
    strat = strategy if isinstance(strategy, AllocationStrategy) else AllocationStrategy(str(strategy))
    if type(as_of_date) is not date:
        raise TypeError("as_of_date must be a datetime.date")

    ob_map: dict[str, SettlementObligation] = {}
    for ob in obligations:
        if ob.obligation_key in ob_map:
            raise ValueError(f"Duplicate obligation_key {ob.obligation_key!r}")
        ob_map[ob.obligation_key] = ob

    adj_by_key: dict[str, Decimal] = {k: _ZERO for k in ob_map}
    for adj in adjustments:
        if adj.target_obligation_key not in ob_map:
            raise KeyError(f"RecognisedAdjustment references unknown obligation {adj.target_obligation_key!r}")
        if ob_map[adj.target_obligation_key].currency != adj.currency:
            raise ValueError(
                f"RecognisedAdjustment {adj.adjustment_id!r} currency ({adj.currency}) mismatches obligation currency"
            )
        adj_by_key[adj.target_obligation_key] += adj.signed_amount

    eff_due: dict[str, Decimal] = {
        k: ob.due_amount + adj_by_key[k] for k, ob in ob_map.items()
    }
    confirmed_by_key: dict[str, Decimal] = {k: _ZERO for k in ob_map}
    reversed_by_key: dict[str, Decimal] = {k: _ZERO for k in ob_map}
    alloc_ids_by_key: dict[str, list[str]] = {k: [] for k in ob_map}

    allocations: list[SettlementAllocationEntry] = []
    excess_credits: list[PaymentExcessCredit] = []
    alloc_counter = 0

    def _record_alloc(
        ev: SettlementPaymentEvent,
        target_key: str,
        signed_amt: Decimal,
    ) -> None:
        nonlocal alloc_counter
        alloc_counter += 1
        aid = f"SA-{alloc_counter:04d}"
        allocations.append(
            SettlementAllocationEntry(
                allocation_id=aid,
                event_id=ev.event_id,
                payment_id=ev.payment_id,
                target_obligation_key=target_key,
                signed_amount=signed_amt,
                currency=ev.currency,
                strategy=strat,
                source_system=ev.source_system,
                external_transaction_id=ev.external_transaction_id,
            )
        )
        alloc_ids_by_key[target_key].append(aid)
        if signed_amt >= _ZERO:
            confirmed_by_key[target_key] += signed_amt
        else:
            reversed_by_key[target_key] += abs(signed_amt)

    # Index explicit instructions by event_id
    explicit_by_event: dict[str, list[ExplicitAllocationInstruction]] = {}
    for instr in explicit_instructions:
        explicit_by_event.setdefault(instr.event_id, []).append(instr)

    # Track allocations created by each event_id so reversals can unwind exact prior allocations
    allocs_by_event: dict[str, list[tuple[str, Decimal]]] = {}

    for ev in events:
        if ev.kind.is_reversal_or_return:
            # Unwind prior event allocations if linked via prior_event_id, or target obligation directly
            if ev.prior_event_id is not None and ev.prior_event_id in allocs_by_event:
                remaining_rev = ev.amount
                for t_key, orig_amt in allocs_by_event[ev.prior_event_id]:
                    if remaining_rev <= _ZERO:
                        break
                    rev_slice = min(orig_amt, remaining_rev)
                    _record_alloc(ev, t_key, -rev_slice)
                    remaining_rev -= rev_slice
            else:
                target_key: str | None = None
                if ev.target_cashflow_id is not None and str(ev.target_cashflow_id) in ob_map:
                    target_key = str(ev.target_cashflow_id)
                elif ev.target_invoice_id is not None and str(ev.target_invoice_id) in ob_map:
                    target_key = str(ev.target_invoice_id)
                elif ev.target_obligation_id is not None:
                    for k, ob in ob_map.items():
                        if ob.obligation_id == ev.target_obligation_id:
                            target_key = k
                            break
                if target_key is not None and ev.amount > _ZERO:
                    _record_alloc(ev, target_key, -ev.amount)
            continue

        if not ev.kind.is_executed_receipt or ev.amount == _ZERO:
            # Instructed, initiated, failed, rejected, disputed, or cancelled events do NOT settle balances!
            continue

        ev_records: list[tuple[str, Decimal]] = []

        if strat is AllocationStrategy.EXPLICIT_USER:
            instrs = explicit_by_event.get(ev.event_id, [])
            total_instr = sum((i.allocated_amount for i in instrs), _ZERO)
            if total_instr > ev.amount:
                raise ValueError(
                    f"Explicit allocations ({total_instr}) exceed payment event {ev.event_id} amount ({ev.amount})"
                )
            for instr in instrs:
                if instr.target_obligation_key not in ob_map:
                    raise KeyError(f"Explicit allocation references unknown obligation {instr.target_obligation_key!r}")
                ob = ob_map[instr.target_obligation_key]
                if ob.currency != ev.currency:
                    raise ValueError(
                        f"Currency mismatch allocating {ev.currency} payment to {ob.currency} obligation {ob.obligation_key}"
                    )
                _record_alloc(ev, ob.obligation_key, instr.allocated_amount)
                ev_records.append((ob.obligation_key, instr.allocated_amount))
            leftover = ev.amount - total_instr
            if leftover > _ZERO:
                excess_credits.append(
                    PaymentExcessCredit(
                        event_id=ev.event_id,
                        payment_id=ev.payment_id,
                        currency=ev.currency,
                        unallocated_amount=leftover,
                        source_system=ev.source_system,
                        external_transaction_id=ev.external_transaction_id,
                    )
                )

        elif strat is AllocationStrategy.SPECIFIC_CASHFLOW:
            targets = [
                ob for ob in _eligible_obligations_for_event(ev, obligations)
                if ev.target_cashflow_id is not None and ob.cashflow_id == ev.target_cashflow_id
            ]
            if len(targets) == 1:
                # Allocate entire payment to the targeted cashflow so overpayment surfaces as negative outstanding!
                _record_alloc(ev, targets[0].obligation_key, ev.amount)
                ev_records.append((targets[0].obligation_key, ev.amount))
            else:
                excess_credits.append(
                    PaymentExcessCredit(
                        event_id=ev.event_id,
                        payment_id=ev.payment_id,
                        currency=ev.currency,
                        unallocated_amount=ev.amount,
                        source_system=ev.source_system,
                        external_transaction_id=ev.external_transaction_id,
                    )
                )

        elif strat is AllocationStrategy.SPECIFIC_INVOICE:
            targets = [
                ob for ob in _eligible_obligations_for_event(ev, obligations)
                if ev.target_invoice_id is not None and ob.invoice_id == ev.target_invoice_id
            ]
            if len(targets) == 1:
                _record_alloc(ev, targets[0].obligation_key, ev.amount)
                ev_records.append((targets[0].obligation_key, ev.amount))
            elif len(targets) > 1:
                remaining = ev.amount
                for ob in sorted(targets, key=lambda o: (o.priority_rank, o.due_date or date.max, o.obligation_key)):
                    if remaining <= _ZERO:
                        break
                    cur_out = eff_due[ob.obligation_key] - (confirmed_by_key[ob.obligation_key] - reversed_by_key[ob.obligation_key])
                    if cur_out <= _ZERO:
                        continue
                    take = min(cur_out, remaining)
                    _record_alloc(ev, ob.obligation_key, take)
                    ev_records.append((ob.obligation_key, take))
                    remaining -= take
                if remaining > _ZERO:
                    excess_credits.append(
                        PaymentExcessCredit(
                            event_id=ev.event_id,
                            payment_id=ev.payment_id,
                            currency=ev.currency,
                            unallocated_amount=remaining,
                            source_system=ev.source_system,
                            external_transaction_id=ev.external_transaction_id,
                        )
                    )
            else:
                excess_credits.append(
                    PaymentExcessCredit(
                        event_id=ev.event_id,
                        payment_id=ev.payment_id,
                        currency=ev.currency,
                        unallocated_amount=ev.amount,
                        source_system=ev.source_system,
                        external_transaction_id=ev.external_transaction_id,
                    )
                )

        elif strat is AllocationStrategy.PROPORTIONAL:
            eligible = _eligible_obligations_for_event(ev, obligations)
            open_obs = [
                (ob, eff_due[ob.obligation_key] - (confirmed_by_key[ob.obligation_key] - reversed_by_key[ob.obligation_key]))
                for ob in eligible
            ]
            open_obs = [(ob, out) for ob, out in open_obs if out > _ZERO]
            total_open = sum((out for _, out in open_obs), _ZERO)
            if total_open <= _ZERO:
                excess_credits.append(
                    PaymentExcessCredit(
                        event_id=ev.event_id,
                        payment_id=ev.payment_id,
                        currency=ev.currency,
                        unallocated_amount=ev.amount,
                        source_system=ev.source_system,
                        external_transaction_id=ev.external_transaction_id,
                    )
                )
            else:
                allocatable = min(ev.amount, total_open)
                allocated_so_far = _ZERO
                for idx, (ob, out) in enumerate(open_obs):
                    if idx == len(open_obs) - 1:
                        share = allocatable - allocated_so_far
                    else:
                        share = (allocatable * out) / total_open
                    if share > _ZERO:
                        _record_alloc(ev, ob.obligation_key, share)
                        ev_records.append((ob.obligation_key, share))
                        allocated_so_far += share
                leftover = ev.amount - allocatable
                if leftover > _ZERO:
                    excess_credits.append(
                        PaymentExcessCredit(
                            event_id=ev.event_id,
                            payment_id=ev.payment_id,
                            currency=ev.currency,
                            unallocated_amount=leftover,
                            source_system=ev.source_system,
                            external_transaction_id=ev.external_transaction_id,
                        )
                    )

        elif strat in {AllocationStrategy.OLDEST_FIRST, AllocationStrategy.CONTRACTUAL_PRIORITY}:
            eligible = _eligible_obligations_for_event(ev, obligations)
            if strat is AllocationStrategy.OLDEST_FIRST:
                ordered = sorted(eligible, key=lambda o: (o.due_date or date.max, o.obligation_key))
            else:
                ordered = sorted(eligible, key=lambda o: (o.priority_rank, o.due_date or date.max, o.obligation_key))
            remaining = ev.amount
            for ob in ordered:
                if remaining <= _ZERO:
                    break
                cur_out = eff_due[ob.obligation_key] - (
                    confirmed_by_key[ob.obligation_key] - reversed_by_key[ob.obligation_key]
                )
                if cur_out <= _ZERO:
                    continue
                take = min(cur_out, remaining)
                _record_alloc(ev, ob.obligation_key, take)
                ev_records.append((ob.obligation_key, take))
                remaining -= take
            if remaining > _ZERO:
                excess_credits.append(
                    PaymentExcessCredit(
                        event_id=ev.event_id,
                        payment_id=ev.payment_id,
                        currency=ev.currency,
                        unallocated_amount=remaining,
                        source_system=ev.source_system,
                        external_transaction_id=ev.external_transaction_id,
                    )
                )

        allocs_by_event[ev.event_id] = ev_records

    positions: dict[str, ObligationSettlementPosition] = {}
    for k, ob in ob_map.items():
        conf = confirmed_by_key[k]
        rev = reversed_by_key[k]
        net_alloc = conf - rev
        eff = eff_due[k]
        outstanding = eff - net_alloc
        excess = max(-outstanding, _ZERO)

        if rev > _ZERO and net_alloc <= _ZERO:
            pstatus = PaymentStatus.REVERSED
        elif eff == _ZERO or outstanding <= _ZERO:
            pstatus = PaymentStatus.PAID
        elif net_alloc > _ZERO:
            pstatus = PaymentStatus.PARTIALLY_PAID
        else:
            pstatus = PaymentStatus.UNPAID

        # derive_due_status strictly enforces that passing due_date produces OVERDUE, NEVER PAID!
        due_st = derive_due_status(
            evaluation_at=as_of_date,
            payment_deadline=ob.due_date,
            outstanding_amount=max(outstanding, _ZERO),
            payment_status=pstatus,
        )

        positions[k] = ObligationSettlementPosition(
            obligation_key=k,
            currency=ob.currency,
            original_due_amount=ob.due_amount,
            recognised_adjustments=adj_by_key[k],
            effective_due_amount=eff,
            confirmed_allocated=conf,
            reversed_or_returned=rev,
            net_allocated=net_alloc,
            outstanding_amount=outstanding,
            excess_credit_amount=excess,
            payment_status=pstatus,
            due_status=due_st,
            due_date=ob.due_date,
            cashflow_id=ob.cashflow_id,
            invoice_id=ob.invoice_id,
            obligation_id=ob.obligation_id,
            allocation_ids=tuple(alloc_ids_by_key[k]),
        )

    return AllocationResult(
        strategy=strat,
        as_of_date=as_of_date,
        allocations=tuple(allocations),
        positions=positions,
        excess_credits=tuple(excess_credits),
    )
