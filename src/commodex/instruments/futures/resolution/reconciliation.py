"""Reconciliation of derived holdings and variation against clearing statements.

A clearing statement is the clearing house's own record of an account's
holding at a session's close and the variation it paid. Commodex derives
both from trades and settlement prices; this step compares them, session by
session, and reports every difference. A difference is a finding, never a
correction: the derived values are not overwritten.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ..exceptions import FuturesValidationError
from ..results.diagnostics import ComponentStatus, Severity
from ..types import exact_decimal

__all__ = ["ClearingStatement", "ReconciliationBreak", "ReconciliationResult", "reconcile_statements",
           "resolve_reconciliation"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ClearingStatement:
    statement_id: str
    account_id: str
    instrument_id: str
    session: date
    net_contracts: int  # signed holding at the session's close
    received_at: datetime
    variation: Decimal | None = None  # signed variation for the session, in the settlement currency
    currency: str | None = None
    source: str = ""

    def __post_init__(self):
        if not self.statement_id or not self.account_id or not self.instrument_id:
            raise FuturesValidationError("A clearing statement needs an id, an account and an instrument")
        if type(self.session) is not date:
            raise FuturesValidationError("session must be a date")
        if isinstance(self.net_contracts, bool) or not isinstance(self.net_contracts, int):
            raise FuturesValidationError("net_contracts must be a whole number of contracts")
        if not isinstance(self.received_at, datetime) or self.received_at.utcoffset() is None:
            raise FuturesValidationError("received_at must be a timezone-aware datetime")
        if self.variation is not None:
            object.__setattr__(self, "variation", exact_decimal(self.variation, "variation"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ReconciliationBreak:
    statement_id: str
    session: date
    field: str  # "holding", "variation" or "session"
    derived: object
    statement: object

    @property
    def difference(self) -> Decimal | None:
        if isinstance(self.derived, (int, Decimal)) and isinstance(self.statement, (int, Decimal)):
            return Decimal(self.statement) - Decimal(self.derived)
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class ReconciliationResult:
    status: ComponentStatus
    statements: tuple[ClearingStatement, ...] = ()
    breaks: tuple[ReconciliationBreak, ...] = ()
    unmatched: tuple[str, ...] = ()  # statements for sessions the chain does not hold yet

    @property
    def reconciled(self) -> bool:
        return not self.breaks and not self.unmatched


def reconcile_statements(chain, statements) -> ReconciliationResult:
    """Compare each statement with the chain period of its session: closing holding, then variation."""
    periods = {p.session.session: p for p in chain.periods}
    statements = tuple(sorted(statements, key=lambda s: (s.session, s.statement_id)))
    breaks, unmatched = [], []
    for statement in statements:
        period = periods.get(statement.session)
        if period is None:
            unmatched.append(statement.statement_id)
            continue
        if period.closing_holding != statement.net_contracts:
            breaks.append(ReconciliationBreak(statement_id=statement.statement_id, session=statement.session,
                                              field="holding", derived=period.closing_holding,
                                              statement=statement.net_contracts))
        if statement.variation is not None:
            derived = period.variation
            if derived is None or derived != statement.variation:
                breaks.append(ReconciliationBreak(statement_id=statement.statement_id, session=statement.session,
                                                  field="variation", derived=derived, statement=statement.variation))
    status = ComponentStatus.RESOLVED if not breaks and not unmatched else ComponentStatus.PARTIAL
    return ReconciliationResult(status=status, statements=statements, breaks=tuple(breaks),
                                unmatched=tuple(unmatched))


def resolve_reconciliation(state) -> ReconciliationResult | None:
    """Reconcile the holding's chain against the statements received by the cutoff."""
    inputs = state.inputs
    chain = state.settlement.chain if state.settlement is not None else None
    if inputs.account_id is None:
        return None
    iid, account = str(state.instrument.instrument_id), str(inputs.account_id)
    statements = tuple(s for s in inputs.statements if s.account_id == account and s.instrument_id == iid
                       and s.received_at <= state.known_at and s.session <= state.as_of.date())
    if not statements:
        return None
    if chain is None:
        state.diagnose("reconciliation", "no_chain", "clearing statements were supplied but no settlement chain "
                       "could be built to compare them with", Severity.UNRESOLVED)
        return ReconciliationResult(status=ComponentStatus.UNRESOLVED, statements=statements)
    result = reconcile_statements(chain, statements)
    for item in result.breaks:
        state.diagnose("reconciliation", "statement_break",
                       f"{item.field} on {item.session.isoformat()}: derived {item.derived}, "
                       f"statement {item.statement_id} shows {item.statement}", Severity.WARNING)
    for statement_id in result.unmatched:
        state.diagnose("reconciliation", "statement_unmatched",
                       f"statement {statement_id} is for a session the chain does not yet hold")
    return result
