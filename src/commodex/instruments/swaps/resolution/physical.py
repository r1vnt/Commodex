"""Resolution of a physical exchange: each delivery and payment against the records known at the cutoff.

A physical exchange (location, quality, time or spot-forward) has no payment
legs to net, so it does not pass through the period steps. ``resolve_swap``
hands it here. Every obligation the exchange creates is reported with its
state at the cutoff, from supplied :class:`ExchangeRecord` entries received
by then:

============== ================================================================
State          Meaning
============== ================================================================
scheduled      its window has not opened
due            inside its window, nothing recorded yet
overdue        its window has closed and it is not fully met (a warning)
partly_met     some quantity or money recorded, less than owed
met            recorded in full
============== ================================================================

A record for more than is owed is refused as conflicting, not netted
against anything. The exchange is completed when every obligation is met.
With ``parties`` (role to party), every obligation names the real obligor
and beneficiary.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ..contracts.physical_exchange import (
    ExchangeObligation,
    ObligationKind,
    PhysicalExchange,
)
from ..enums import ContractState
from ..exceptions import SwapValidationError
from ..results.diagnostics import Diagnostic, Severity

__all__ = ["ExchangeObligationResult", "ExchangeObligationState", "ExchangeRecord", "ResolvedPhysicalExchange",
           "resolve_physical_exchange"]


class ExchangeObligationState(StrEnum):
    SCHEDULED = "scheduled"
    DUE = "due"
    OVERDUE = "overdue"
    PARTLY_MET = "partly_met"
    MET = "met"


@dataclass(frozen=True, slots=True, kw_only=True)
class ExchangeRecord:
    """A supplied record that an exchange obligation was met, wholly or in part.

    ``quantity`` for a delivery, ``amount`` for a payment; ``received_at`` is
    when Commodex learnt of it, so a resolution at an earlier cutoff ignores it.
    """

    record_id: str
    obligation_id: str
    settled_on: date
    received_at: datetime
    quantity: Decimal | None = None
    amount: Decimal | None = None
    source: str | None = None

    def __post_init__(self):
        if (self.quantity is None) == (self.amount is None):
            raise SwapValidationError(f"Exchange record {self.record_id} states a quantity or an amount")
        for name in ("quantity", "amount"):
            value = getattr(self, name)
            if value is not None:
                value = Decimal(str(value))
                if value <= 0:
                    raise SwapValidationError(f"Exchange record {self.record_id}: {name} is positive")
                object.__setattr__(self, name, value)
        if type(self.settled_on) is not date:
            raise SwapValidationError("settled_on must be a date")
        if not isinstance(self.received_at, datetime) or self.received_at.tzinfo is None:
            raise SwapValidationError("received_at is a time-zone-aware datetime")


@dataclass(frozen=True, slots=True, kw_only=True)
class ExchangeObligationResult:
    obligation: ExchangeObligation
    state: ExchangeObligationState
    owed: Decimal  # quantity for a delivery, money for a payment
    met: Decimal
    records: tuple[ExchangeRecord, ...] = ()
    obligor_id: str | None = None
    beneficiary_id: str | None = None

    @property
    def outstanding(self) -> Decimal:
        return self.owed - self.met

    @property
    def obligation_id(self) -> str:
        return self.obligation.obligation_id


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedPhysicalExchange:
    exchange_id: str
    as_of: datetime
    contract_state: ContractState
    obligations: tuple[ExchangeObligationResult, ...]
    diagnostics: tuple[Diagnostic, ...] = ()
    parties: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "parties", MappingProxyType(dict(self.parties)))

    def of(self, kind: ObligationKind) -> tuple[ExchangeObligationResult, ...]:
        return tuple(o for o in self.obligations if o.obligation.kind is kind)

    @property
    def outstanding(self) -> tuple[ExchangeObligationResult, ...]:
        return tuple(o for o in self.obligations if o.state is not ExchangeObligationState.MET)


def _party_id(parties, role) -> str | None:
    party = parties.get(str(role.value)) if parties else None
    return None if party is None else str(getattr(party, "party_id", party))


def resolve_physical_exchange(exchange: PhysicalExchange, context, inputs=None) -> ResolvedPhysicalExchange:
    """Every obligation of ``exchange`` at the context's cutoff, from ``inputs.exchange_records``."""
    if not isinstance(exchange, PhysicalExchange):
        raise SwapValidationError(f"Expected a PhysicalExchange, not {type(exchange).__name__}")
    known_at, day = context.cutoff, context.effective_at.date()
    records: Sequence[ExchangeRecord] = tuple(getattr(inputs, "exchange_records", ()) or ())
    parties = dict(getattr(inputs, "parties", {}) or {})
    obligations = exchange.obligations()
    ids = {o.obligation_id for o in obligations}
    diagnostics: list[Diagnostic] = []

    def diagnose(code, message, severity, obligation_id=None):
        diagnostics.append(Diagnostic(step="physical", code=code, message=message, severity=severity,
                                      period_id=obligation_id))

    for record in records:
        if record.obligation_id not in ids:
            raise SwapValidationError(f"Exchange record {record.record_id} names obligation {record.obligation_id}, "
                                      f"which {exchange.exchange_id} does not have")
    results = []
    for obligation in obligations:
        delivery = obligation.kind is ObligationKind.DELIVERY
        owed = obligation.quantity if delivery else obligation.amount
        known = tuple(sorted((r for r in records if r.obligation_id == obligation.obligation_id
                              and r.received_at <= known_at), key=lambda r: (r.settled_on, r.record_id)))
        wrong = [r.record_id for r in known if (r.quantity is None) == delivery]
        if wrong:
            raise SwapValidationError(f"Records {wrong} for {obligation.obligation_id} state "
                                      f"{'an amount' if delivery else 'a quantity'}; a "
                                      f"{obligation.kind.value} records {'a quantity' if delivery else 'an amount'}")
        met = sum(((r.quantity if delivery else r.amount) for r in known), start=Decimal(0))
        if met > owed:
            diagnose("exchange_record_exceeds_obligation", f"{obligation.obligation_id}: {met} recorded against "
                     f"{owed} owed; the records conflict and are not applied", Severity.UNRESOLVED,
                     obligation.obligation_id)
            met, known = Decimal(0), ()
        if met == owed:
            state = ExchangeObligationState.MET
        elif day > obligation.due_end:
            state = ExchangeObligationState.OVERDUE
            diagnose("exchange_obligation_overdue", f"{obligation.obligation_id} was due by {obligation.due_end}; "
                     f"{owed - met} {obligation.unit or obligation.currency} outstanding", Severity.WARNING,
                     obligation.obligation_id)
        elif met:
            state = ExchangeObligationState.PARTLY_MET
        elif day >= obligation.due_start:
            state = ExchangeObligationState.DUE
        else:
            state = ExchangeObligationState.SCHEDULED
        results.append(ExchangeObligationResult(
            obligation=obligation, state=state, owed=owed, met=met, records=known,
            obligor_id=_party_id(parties, obligation.obligor),
            beneficiary_id=_party_id(parties, obligation.beneficiary)))
    if all(r.state is ExchangeObligationState.MET for r in results):
        contract = ContractState.COMPLETED
    elif day < exchange.trade_date:
        contract = ContractState.CREATED
    else:
        contract = ContractState.ACTIVE
    return ResolvedPhysicalExchange(exchange_id=exchange.exchange_id, as_of=context.effective_at,
                                    contract_state=contract, obligations=tuple(results),
                                    diagnostics=tuple(diagnostics),
                                    parties={k: str(getattr(v, "party_id", v)) for k, v in parties.items()})
