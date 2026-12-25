"""Matching tenders to long holdings.

Assignments are normally supplied by the clearing house. For simulation,
:func:`simulate_assignments` offers two deterministic allocations, oldest
long first and pro rata. Every simulated assignment is labelled
``SIMULATED`` and :func:`apply_assignments` refuses to book one unless told
explicitly that this is a simulation.

Booking an assignment removes the contracts from both the short tendering
account and the assigned long account, at the delivery settlement price,
and creates one delivery obligation per assignment.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ..base import FuturesInstrument
from ..enums import LotMethod
from ..exceptions import FuturesHoldingError, FuturesValidationError
from ..identifiers import AccountId
from ..positions.ledger import PositionLedger
from ..positions.lots import match_lots
from ..types import exact_decimal
from .tender import TenderBook

__all__ = [
    "Assignment",
    "AssignmentMethod",
    "AssignmentResult",
    "AssignmentSource",
    "apply_assignments",
    "simulate_assignments",
]


class AssignmentSource(StrEnum):
    SUPPLIED = "supplied"  # from the clearing house
    SIMULATED = "simulated"


class AssignmentMethod(StrEnum):
    OLDEST_LONG_FIRST = "oldest_long_first"
    PRO_RATA = "pro_rata"


@dataclass(frozen=True, slots=True, kw_only=True)
class Assignment:
    assignment_id: str
    tender_id: str
    long_account: AccountId
    contracts: int
    assigned_at: datetime
    source: AssignmentSource = AssignmentSource.SUPPLIED
    method: AssignmentMethod | None = None  # for simulated assignments
    reference: str = ""  # clearing house reference

    def __post_init__(self):
        if not isinstance(self.assignment_id, str) or not self.assignment_id.strip():
            raise FuturesValidationError("assignment_id is required")
        object.__setattr__(self, "long_account", AccountId(self.long_account))
        object.__setattr__(self, "source", AssignmentSource(self.source))
        if self.method is not None:
            object.__setattr__(self, "method", AssignmentMethod(self.method))
        if type(self.contracts) is not int or self.contracts <= 0:
            raise FuturesValidationError("An assignment is for a positive whole number of contracts")
        if not isinstance(self.assigned_at, datetime) or self.assigned_at.utcoffset() is None:
            raise FuturesValidationError("assigned_at must be timezone-aware")
        if self.source is AssignmentSource.SIMULATED and self.method is None:
            raise FuturesValidationError("A simulated assignment names its method")

    @property
    def simulated(self) -> bool:
        return self.source is AssignmentSource.SIMULATED

    @property
    def obligation_id(self) -> str:
        return f"DLV:{self.assignment_id}"


@dataclass(frozen=True, slots=True, kw_only=True)
class AssignmentResult:
    ledger: PositionLedger
    book: TenderBook
    assignments: tuple[Assignment, ...]

    @property
    def obligation_ids(self) -> tuple[str, ...]:
        return tuple(a.obligation_id for a in self.assignments)


def apply_assignments(ledger: PositionLedger, book: TenderBook, assignments: Iterable[Assignment], *, price,
                      recorded_at: datetime | None = None, allow_simulated: bool = False,
                      by: str = "clearing house") -> AssignmentResult:
    """Book ``assignments``: close the tendered short and the assigned long contracts at ``price``."""
    price = exact_decimal(price, "price")
    instrument = book.instrument
    assignments = tuple(assignments)
    for assignment in assignments:
        if assignment.simulated and not allow_simulated:
            raise FuturesValidationError(f"Assignment {assignment.assignment_id} is simulated; pass "
                                         "allow_simulated=True to book it in a simulation")
        tender = book.tender(assignment.tender_id)
        if assignment.long_account == tender.account_id:
            raise FuturesValidationError("A tender cannot be assigned to the account that tendered it")
        book = book.record_assigned(tender.tender_id, assignment.contracts, at=assignment.assigned_at, by=by)
        for account, side, suffix in ((tender.account_id, "sell", "S"), (assignment.long_account, "buy", "L")):
            ledger = ledger.record_assignment(
                event_id=f"ASG:{assignment.assignment_id}:{suffix}", account_id=account, instrument=instrument,
                contracts=assignment.contracts, obligation_ids=(assignment.obligation_id,), price=price,
                occurred_at=assignment.assigned_at, recorded_at=recorded_at or assignment.assigned_at, side=side)
    return AssignmentResult(ledger=ledger, book=book, assignments=assignments)


def _long_queue(ledger: PositionLedger, instrument: FuturesInstrument, at: datetime, method: AssignmentMethod):
    """``[(account, contracts, opened_at, event_id)]`` of long contracts available for assignment."""
    queue = []
    for account in ledger.accounts_in(instrument.instrument_id):
        holding = ledger.holding(account, instrument, at)
        if not holding.long_contracts:
            continue
        if method is AssignmentMethod.PRO_RATA:
            queue.append((account, holding.long_contracts, None, ""))
            continue
        report = match_lots(ledger, account, instrument, at, method=LotMethod.FIFO)
        lots = [lot for lot in report.open_lots if lot.side.value == "buy"]
        for lot in lots:
            queue.append((account, lot.contracts, lot.opened_at, lot.open_event_id))
    return queue


def simulate_assignments(ledger: PositionLedger, book: TenderBook, *, at: datetime,
                         method: AssignmentMethod | str = AssignmentMethod.OLDEST_LONG_FIRST,
                         prefix: str = "SIM") -> tuple[Assignment, ...]:
    """A deterministic allocation of every open tender to long holdings, labelled SIMULATED.

    Tenders are taken in submission order. Oldest long first uses each long
    lot's opening time (ties by account, then event). Pro rata splits each
    tender in proportion to long holdings, largest remainders first, ties by
    account id.
    """
    method = AssignmentMethod(method)
    instrument = book.instrument
    queue = _long_queue(ledger, instrument, at, method)
    available = {}
    for account, size, _, _ in queue:
        available[account] = available.get(account, 0) + size
    out, counter = [], 0
    for tender in sorted(book.open_tenders(at), key=lambda t: (t.submitted_at, t.tender_id)):
        need = book.outstanding(tender.tender_id, at)
        candidates = {a: n for a, n in available.items() if a != tender.account_id and n > 0}
        if sum(candidates.values()) < need:
            raise FuturesHoldingError(f"Only {sum(candidates.values())} long contracts are available for "
                                      f"tender {tender.tender_id} ({need} needed)")
        if method is AssignmentMethod.OLDEST_LONG_FIRST:
            shares: dict[AccountId, int] = {}
            ordered = sorted((q for q in queue if q[0] != tender.account_id),
                             key=lambda q: (q[2], str(q[0]), q[3]))
            used = {a: 0 for a in candidates}
            for account, size, _, _ in ordered:
                if need == 0:
                    break
                free = min(size, candidates.get(account, 0) - used.get(account, 0))
                take = min(free, need)
                if take > 0:
                    shares[account] = shares.get(account, 0) + take
                    used[account] += take
                    need -= take
        else:
            total = sum(candidates.values())
            exact = {a: Decimal(n) * need / total for a, n in candidates.items()}
            shares = {a: int(v) for a, v in exact.items()}
            remainder = need - sum(shares.values())
            for account in sorted(exact, key=lambda a: (-(exact[a] - int(exact[a])), str(a)))[:remainder]:
                shares[account] += 1
        for account in sorted(shares, key=str):
            if shares[account]:
                counter += 1
                available[account] -= shares[account]
                out.append(Assignment(assignment_id=f"{prefix}-{tender.tender_id}-{counter}",
                                      tender_id=tender.tender_id, long_account=account, contracts=shares[account],
                                      assigned_at=at, source=AssignmentSource.SIMULATED, method=method))
        if method is AssignmentMethod.OLDEST_LONG_FIRST:  # consume lots in the queue
            remaining = dict(shares)
            new_queue = []
            for account, size, opened, event in sorted(queue, key=lambda q: (q[2], str(q[0]), q[3])):
                take = min(size, remaining.get(account, 0))
                remaining[account] = remaining.get(account, 0) - take
                if size - take:
                    new_queue.append((account, size - take, opened, event))
            queue = new_queue
    return tuple(out)
