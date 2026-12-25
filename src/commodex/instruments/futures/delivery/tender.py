"""Notices of intention to deliver: submission, withdrawal and rejection.

A short holder tenders contracts during the notice period. The
:class:`TenderBook` is append-only: a withdrawal or rejection is a new event
and the original tender stays in the history. A tender is refused when the
account does not hold enough short contracts not already tendered, or when it
falls outside the contract's notice period.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from ..base import FuturesInstrument
from ..exceptions import FuturesHoldingError, FuturesValidationError, InvalidTenderError
from ..expiry.dates import contract_dates
from ..identifiers import AccountId
from ..positions.ledger import PositionLedger
from .eligibility import (
    ChoiceDimension,
    DeliverableSpec,
    DeliveryCandidate,
    DeliveryChoice,
    DeliveryRights,
    EligibilityStatus,
    check_eligibility,
)

__all__ = ["DeliveryTender", "TenderBook", "TenderEvent", "TenderEventKind", "TenderStatus"]


class TenderStatus(StrEnum):
    SUBMITTED = "submitted"
    PARTIALLY_ASSIGNED = "partially_assigned"
    ASSIGNED = "assigned"
    WITHDRAWN = "withdrawn"
    REJECTED = "rejected"


class TenderEventKind(StrEnum):
    WITHDRAWN = "withdrawn"
    REJECTED = "rejected"
    ASSIGNED = "assigned"


def _aware(value, name):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise FuturesValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryTender:
    tender_id: str
    instrument: FuturesInstrument
    account_id: AccountId  # the short holder
    contracts: int
    submitted_at: datetime
    candidate: DeliveryCandidate | None = None
    choices: tuple[DeliveryChoice, ...] = ()
    withdrawable_until: datetime | None = None  # None: not withdrawable once submitted
    pending_details: tuple[ChoiceDimension, ...] = ()  # restricted details still to be declared (set by submit)

    def __post_init__(self):
        if not isinstance(self.tender_id, str) or not self.tender_id.strip():
            raise FuturesValidationError("tender_id is required")
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        if type(self.contracts) is not int or self.contracts <= 0:
            raise FuturesValidationError("A tender is for a positive whole number of contracts")
        _aware(self.submitted_at, "submitted_at")
        object.__setattr__(self, "choices", tuple(self.choices))
        object.__setattr__(self, "pending_details", tuple(ChoiceDimension(d) for d in self.pending_details))
        if self.withdrawable_until is not None:
            _aware(self.withdrawable_until, "withdrawable_until")


@dataclass(frozen=True, slots=True, kw_only=True)
class TenderEvent:
    tender_id: str
    kind: TenderEventKind
    at: datetime
    by: str
    reason: str = ""
    contracts: int = 0  # assigned contracts, for ASSIGNED

    def __post_init__(self):
        object.__setattr__(self, "kind", TenderEventKind(self.kind))
        _aware(self.at, "at")
        if self.kind is not TenderEventKind.ASSIGNED and not self.reason.strip():
            raise FuturesValidationError(f"A {self.kind.value} tender states a reason")


@dataclass(frozen=True, slots=True, kw_only=True)
class TenderBook:
    instrument: FuturesInstrument
    tenders: tuple[DeliveryTender, ...] = ()
    events: tuple[TenderEvent, ...] = ()

    def tender(self, tender_id: str) -> DeliveryTender:
        for t in self.tenders:
            if t.tender_id == tender_id:
                return t
        raise FuturesValidationError(f"Unknown tender {tender_id}")

    def _events(self, tender_id, at=None):
        return [e for e in self.events if e.tender_id == tender_id and (at is None or e.at <= at)]

    def assigned(self, tender_id: str, at: datetime | None = None) -> int:
        return sum(e.contracts for e in self._events(tender_id, at) if e.kind is TenderEventKind.ASSIGNED)

    def status(self, tender_id: str, at: datetime | None = None) -> TenderStatus:
        tender = self.tender(tender_id)
        if at is not None and tender.submitted_at > at:
            raise FuturesValidationError(f"Tender {tender_id} was not yet submitted at {at.isoformat()}")
        events = self._events(tender_id, at)
        for e in events:
            if e.kind is TenderEventKind.WITHDRAWN:
                return TenderStatus.WITHDRAWN
            if e.kind is TenderEventKind.REJECTED:
                return TenderStatus.REJECTED
        done = self.assigned(tender_id, at)
        if done == 0:
            return TenderStatus.SUBMITTED
        return TenderStatus.ASSIGNED if done >= tender.contracts else TenderStatus.PARTIALLY_ASSIGNED

    def outstanding(self, tender_id: str, at: datetime | None = None) -> int:
        """Contracts tendered and still awaiting assignment."""
        if self.status(tender_id, at) in (TenderStatus.WITHDRAWN, TenderStatus.REJECTED):
            return 0
        return self.tender(tender_id).contracts - self.assigned(tender_id, at)

    def open_tenders(self, at: datetime | None = None) -> tuple[DeliveryTender, ...]:
        return tuple(t for t in self.tenders if (at is None or t.submitted_at <= at)
                     and self.outstanding(t.tender_id, at) > 0)

    def tendered_by(self, account_id, at: datetime | None = None) -> int:
        return sum(self.outstanding(t.tender_id, at) for t in self.tenders
                   if t.account_id == AccountId(account_id) and (at is None or t.submitted_at <= at))

    # ---- actions

    def submit(self, tender: DeliveryTender, ledger: PositionLedger, *, spec: DeliverableSpec | None = None,
               rights: DeliveryRights | None = None, allow_incomplete: bool = False) -> TenderBook:
        """Add a tender after checking the notice period, the short holding and, if given, eligibility.

        A stated detail that breaks the rules is always refused. Restricted
        details left blank (a warrant chosen later, a delivery day not yet
        fixed) are refused unless ``allow_incomplete``; the tender then
        records them as ``pending_details``, and they must be supplied with
        :meth:`DeliveryCase.complete_details` before the transfer.
        """
        if tender.instrument.instrument_id != self.instrument.instrument_id:
            raise FuturesValidationError("The tender is for another contract")
        if any(t.tender_id == tender.tender_id for t in self.tenders):
            raise FuturesValidationError(f"Tender id {tender.tender_id} is already used")
        if not self.instrument.settlement_terms.deliverable:
            raise InvalidTenderError(f"{self.instrument.instrument_id} is cash-settled; nothing is tendered")
        dates = contract_dates(self.instrument)
        day = tender.submitted_at.date()
        opens = min((d for d in (dates.first_position, dates.first_notice) if d is not None), default=None)
        if opens is not None and day < opens:
            raise InvalidTenderError(f"Notices open on {opens}; tender {tender.tender_id} is early")
        if dates.last_notice is not None and day > dates.last_notice:
            raise InvalidTenderError(f"Notices closed on {dates.last_notice}; tender {tender.tender_id} is late")
        holding = ledger.holding(tender.account_id, self.instrument, tender.submitted_at)
        available = holding.short_contracts - self.tendered_by(tender.account_id, tender.submitted_at)
        if tender.contracts > available:
            raise FuturesHoldingError(f"Account {tender.account_id} has {available} short contracts not already "
                                      f"tendered; {tender.contracts} cannot be tendered")
        if spec is not None:
            candidate = tender.candidate or DeliveryCandidate(
                quantity=self.instrument.economics.quantity(tender.contracts),
                unit=self.instrument.economics.size_unit)
            result = check_eligibility(spec, candidate)
            if result.status is EligibilityStatus.INELIGIBLE or (
                    result.status is EligibilityStatus.INCOMPLETE and not allow_incomplete):
                raise FuturesValidationError(f"Tender {tender.tender_id}: " + "; ".join(result.reasons))
            tender = replace(tender, pending_details=result.unchecked)
        if rights is not None:
            for choice in tender.choices:
                choice.check(rights)
        return replace(self, tenders=(*self.tenders, tender))

    def withdraw(self, tender_id: str, *, at: datetime, by: str, reason: str) -> TenderBook:
        tender = self.tender(tender_id)
        if tender.withdrawable_until is None or at > tender.withdrawable_until:
            raise FuturesValidationError(f"Tender {tender_id} can no longer be withdrawn")
        if self.status(tender_id, at) is not TenderStatus.SUBMITTED:
            raise FuturesValidationError(f"Tender {tender_id} is {self.status(tender_id, at).value}")
        return replace(self, events=(*self.events, TenderEvent(tender_id=tender_id, kind="withdrawn", at=at, by=by,
                                                                reason=reason)))

    def reject(self, tender_id: str, *, at: datetime, by: str, reason: str) -> TenderBook:
        if self.status(tender_id, at) is not TenderStatus.SUBMITTED:
            raise FuturesValidationError(f"Tender {tender_id} is {self.status(tender_id, at).value}")
        return replace(self, events=(*self.events, TenderEvent(tender_id=tender_id, kind="rejected", at=at, by=by,
                                                                reason=reason)))

    def record_assigned(self, tender_id: str, contracts: int, *, at: datetime, by: str) -> TenderBook:
        if contracts <= 0 or contracts > self.outstanding(tender_id, at):
            raise FuturesValidationError(f"Tender {tender_id} has {self.outstanding(tender_id, at)} contracts "
                                         f"awaiting assignment; {contracts} cannot be assigned")
        return replace(self, events=(*self.events, TenderEvent(tender_id=tender_id, kind="assigned", at=at, by=by,
                                                                contracts=contracts)))
