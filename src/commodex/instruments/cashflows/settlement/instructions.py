"""Payment instructions: what should be paid, by whom, to whom and when, and how each instruction is progressing.

:func:`instructions_for` turns obligations into
:class:`PaymentInstruction` records for whatever is still owed (the full due
amount, or only the outstanding amount when an
:class:`~.allocation.AllocationResult` is given). :func:`instructed_event`
emits the matching ``PAYMENT_INSTRUCTED`` event, which links the payment id
to its obligation so later events can be tracked against it.
:func:`instruction_status` reports where each instruction stands by reading
the payment records for its payment id.

Instructions only describe intent. Nothing here marks anything as paid:
only executed payment events do that, through the allocation engine.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType

from ...specifications.identifiers import _text
from ..enums import SettlementMethod
from ..identifiers import CashFlowId, CurrencyCode, InvoiceId, ObligationId, PaymentId
from ..money import _exact_decimal
from ..references import PartyReference
from .allocation import AllocationResult, SettlementObligation
from .enums import PaymentEventKind, PaymentLifecycleState
from .events import SettlementPaymentEvent
from .payment_records import SettlementPaymentRecord

__all__ = (
    "InstructionProgress",
    "PaymentInstruction",
    "instructed_event",
    "instruction_status",
    "instructions_for",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentInstruction:
    """An intended payment against one obligation."""

    instruction_id: str
    payment_id: PaymentId
    obligation_key: str
    amount: Decimal
    currency: CurrencyCode
    payer: PartyReference
    receiver: PartyReference
    value_date: date
    settlement_method: SettlementMethod = SettlementMethod.CASH_WIRE
    cashflow_id: CashFlowId | None = None
    invoice_id: InvoiceId | None = None
    obligation_id: ObligationId | None = None
    reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "instruction_id", _text(self.instruction_id, "instruction_id"))
        object.__setattr__(self, "obligation_key", _text(self.obligation_key, "obligation_key"))
        if not isinstance(self.payment_id, PaymentId):
            object.__setattr__(self, "payment_id", PaymentId(str(self.payment_id)))
        amt = _exact_decimal(self.amount, "PaymentInstruction.amount")
        if amt <= _ZERO:
            raise ValueError(f"PaymentInstruction.amount must be > 0, got {amt}")
        object.__setattr__(self, "amount", amt)
        if not isinstance(self.currency, CurrencyCode):
            object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        if type(self.value_date) is not date:
            raise TypeError("value_date must be a datetime.date")
        if not isinstance(self.settlement_method, SettlementMethod):
            object.__setattr__(self, "settlement_method", SettlementMethod(str(self.settlement_method)))
        if self.payer.party_id == self.receiver.party_id:
            raise ValueError(f"Instruction {self.instruction_id}: payer and receiver are the same party")


def instructions_for(
    obligations: Iterable[SettlementObligation],
    result: AllocationResult | None = None,
    *,
    value_date: date | None = None,
    id_prefix: str = "PI",
    settlement_method: SettlementMethod | str = SettlementMethod.CASH_WIRE,
) -> tuple[PaymentInstruction, ...]:
    """One instruction per obligation with something to pay, in the order given.

    Without ``result`` the full due amount is instructed; with it, only the
    outstanding amount (settled and overpaid obligations get none). The value
    date is ``value_date`` if given, else the obligation's due date; an
    obligation with neither raises. Instruction and payment ids are
    ``{id_prefix}-{obligation_key}``.
    """
    out: list[PaymentInstruction] = []
    for ob in obligations:
        if not isinstance(ob, SettlementObligation):
            raise TypeError(f"Expected SettlementObligation, got {type(ob).__name__}")
        if result is not None:
            if ob.obligation_key not in result.positions:
                raise KeyError(f"Obligation {ob.obligation_key!r} is not in the allocation result")
            amount = result.positions[ob.obligation_key].outstanding_amount
        else:
            amount = ob.due_amount
        if amount <= _ZERO:
            continue
        vd = value_date or ob.due_date
        if vd is None:
            raise ValueError(f"Obligation {ob.obligation_key!r} has no due date; pass value_date")
        ident = f"{id_prefix}-{ob.obligation_key}"
        out.append(PaymentInstruction(
            instruction_id=ident, payment_id=PaymentId(ident), obligation_key=ob.obligation_key, amount=amount,
            currency=ob.currency, payer=ob.payer, receiver=ob.receiver, value_date=vd,
            settlement_method=settlement_method, cashflow_id=ob.cashflow_id, invoice_id=ob.invoice_id,
            obligation_id=ob.obligation_id, reference=ob.description,
        ))
    return tuple(out)


def instructed_event(
    instruction: PaymentInstruction,
    *,
    event_timestamp: datetime,
    source_system: str,
    event_id: str | None = None,
) -> SettlementPaymentEvent:
    """The ``PAYMENT_INSTRUCTED`` event for ``instruction``, targeting its obligation."""
    if not isinstance(instruction, PaymentInstruction):
        raise TypeError(f"Expected PaymentInstruction, got {type(instruction).__name__}")
    return SettlementPaymentEvent(
        event_id=event_id or f"{instruction.instruction_id}-INSTRUCTED",
        payment_id=instruction.payment_id,
        kind=PaymentEventKind.PAYMENT_INSTRUCTED,
        event_timestamp=event_timestamp,
        amount=instruction.amount,
        currency=instruction.currency,
        payer=instruction.payer,
        receiver=instruction.receiver,
        source_system=source_system,
        value_date=instruction.value_date,
        settlement_method=instruction.settlement_method,
        target_cashflow_id=instruction.cashflow_id,
        target_invoice_id=instruction.invoice_id,
        target_obligation_id=instruction.obligation_id,
        reason=instruction.reference,
        attributes={"instruction_id": instruction.instruction_id, "obligation_key": instruction.obligation_key},
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstructionProgress:
    """How far one instruction has got. ``state`` is None when no event for its payment id exists yet."""

    instruction: PaymentInstruction
    state: PaymentLifecycleState | None
    settled_amount: Decimal
    is_late: bool

    @property
    def remaining_amount(self) -> Decimal:
        return max(self.instruction.amount - self.settled_amount, _ZERO)


def instruction_status(
    instructions: Iterable[PaymentInstruction],
    records: Mapping[PaymentId, SettlementPaymentRecord],
    *,
    as_of: date,
) -> Mapping[str, InstructionProgress]:
    """Progress per instruction id. Late means past the value date with something still to settle."""
    if type(as_of) is not date:
        raise TypeError("as_of must be a datetime.date")
    out: dict[str, InstructionProgress] = {}
    for ins in instructions:
        rec = records.get(ins.payment_id)
        settled = rec.net_amount if rec is not None else _ZERO
        if rec is not None and rec.currency != ins.currency:
            raise ValueError(f"Instruction {ins.instruction_id} is in {ins.currency}, its payment in {rec.currency}")
        out[ins.instruction_id] = InstructionProgress(
            instruction=ins, state=rec.state if rec is not None else None, settled_amount=settled,
            is_late=as_of > ins.value_date and settled < ins.amount,
        )
    return MappingProxyType(out)
