"""Structured immutable query builder for filtering, sorting, paginating, and summarizing cashflows."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from .base import CashFlow
from .collections import CashFlowCollection
from .filtering import (
    CashFlowPredicate,
    by_counterparty,
    by_currency,
    by_date_range,
    by_instrument,
    is_determined,
    is_outstanding,
    is_overdue,
    is_projected,
    is_unresolved,
)
from .identifiers import CurrencyCode, InstrumentId
from .references import PartyReference

__all__ = (
    "CashFlowQueryResult",
    "CashFlowQuery",
    "query_cashflows",
)


@dataclass(frozen=True, kw_only=True)
class CashFlowQueryResult:
    """Result of executing a :class:`CashFlowQuery` against a cashflow collection."""

    matches: CashFlowCollection
    total_matched: int
    offset: int
    limit: int | None
    totals_by_currency: dict[CurrencyCode, Decimal]

    @property
    def returned_count(self) -> int:
        return len(self.matches)


@dataclass(frozen=True, kw_only=True)
class CashFlowQuery:
    """Immutable fluent query combining predicates, sorting, and pagination over :class:`CashFlow` sets."""

    predicates: tuple[CashFlowPredicate, ...] = ()
    sort_by: str = "payment_date"
    reverse: bool = False
    offset_count: int = 0
    limit_count: int | None = None
    perspective_party: PartyReference | str | None = None

    def where(self, predicate: CashFlowPredicate) -> CashFlowQuery:
        if not isinstance(predicate, CashFlowPredicate):
            raise TypeError(f"Expected CashFlowPredicate, got {type(predicate).__name__}")
        return replace(self, predicates=(*self.predicates, predicate))

    def in_currencies(self, *currencies: CurrencyCode | str) -> CashFlowQuery:
        return self.where(by_currency(*currencies))

    def for_instruments(self, *instrument_ids: InstrumentId | str) -> CashFlowQuery:
        return self.where(by_instrument(*instrument_ids))

    def for_counterparty(self, party: PartyReference | str) -> CashFlowQuery:
        return self.where(by_counterparty(party))

    def between_dates(self, start_date: date | None = None, end_date: date | None = None, *, inclusive: bool = True) -> CashFlowQuery:
        return self.where(by_date_range(start_date, end_date, inclusive=inclusive))

    def only_determined(self) -> CashFlowQuery:
        return self.where(is_determined())

    def only_projected(self) -> CashFlowQuery:
        return self.where(is_projected())

    def only_unresolved(self) -> CashFlowQuery:
        return self.where(is_unresolved())

    def only_outstanding(self) -> CashFlowQuery:
        return self.where(is_outstanding())

    def only_overdue(self, as_of_date: date) -> CashFlowQuery:
        return self.where(is_overdue(as_of_date))

    def order_by(self, field: str, *, reverse: bool = False) -> CashFlowQuery:
        return replace(self, sort_by=field, reverse=reverse)

    def offset(self, n: int) -> CashFlowQuery:
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            raise ValueError("offset must be an integer >= 0")
        return replace(self, offset_count=n)

    def limit(self, n: int) -> CashFlowQuery:
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            raise ValueError("limit must be an integer >= 0")
        return replace(self, limit_count=n)

    def with_perspective(self, party: PartyReference | str) -> CashFlowQuery:
        return replace(self, perspective_party=party)

    def execute(self, cashflows: Iterable[CashFlow] | CashFlowCollection) -> CashFlowQueryResult:
        """Execute this query non-mutatingly against `cashflows`."""
        coll = cashflows if isinstance(cashflows, CashFlowCollection) else CashFlowCollection.of(cashflows)
        if self.predicates:
            combined = self.predicates[0]
            for p in self.predicates[1:]:
                combined = combined & p
            filtered = coll.filter(combined)
        else:
            filtered = coll

        ordered = filtered.sort(by=self.sort_by, reverse=self.reverse)
        total = len(ordered)
        start = self.offset_count
        end = None if self.limit_count is None else start + self.limit_count
        sliced = ordered[start:end]

        return CashFlowQueryResult(
            matches=sliced,
            total_matched=total,
            offset=self.offset_count,
            limit=self.limit_count,
            totals_by_currency=sliced.totals_by_currency(perspective_party=self.perspective_party),
        )


def query_cashflows() -> CashFlowQuery:
    """Create a fresh immutable :class:`CashFlowQuery`."""
    return CashFlowQuery()
