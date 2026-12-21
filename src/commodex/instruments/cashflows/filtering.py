"""Reusable composable filtering predicates for CashFlow objects."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from .base import CashFlow
from .enums import (
    AmountCertainty,
    CashFlowCategory,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    CustomCashFlowType,
    DueStatus,
    EconomicPurpose,
    PaymentStatus,
)
from .identifiers import AgreementId, CommodityId, CurrencyCode, InstrumentId
from .money import _exact_decimal
from .projection.models import is_determined_obligation
from .references import PartyReference
from .status import derive_due_status

__all__ = (
    "CashFlowPredicate",
    "by_currency",
    "by_instrument",
    "by_cashflow_type",
    "by_category",
    "by_economic_purpose",
    "by_status",
    "by_direction",
    "by_counterparty",
    "by_agreement",
    "by_commodity",
    "by_date_range",
    "is_determined",
    "is_projected",
    "is_unresolved",
    "is_outstanding",
    "is_overdue",
    "amount_at_least",
    "amount_at_most",
    "has_tag",
    "has_attribute",
)

_TERMINAL = frozenset({CashFlowStatus.SETTLED, CashFlowStatus.CANCELLED, CashFlowStatus.SUPERSEDED, CashFlowStatus.REVERSED})
_PROJECTED = frozenset({AmountCertainty.PROJECTED, AmountCertainty.ESTIMATED, AmountCertainty.SCENARIO})
_UNRESOLVED = frozenset(
    {
        AmountCertainty.UNRESOLVED,
        AmountCertainty.PARTIAL,
        AmountCertainty.FORMULA,
        AmountCertainty.CONDITIONAL,
        AmountCertainty.CONTINGENT,
    }
)


@dataclass(frozen=True, slots=True)
class CashFlowPredicate:
    """Composable boolean predicate supporting ``&`` (AND), ``|`` (OR), and ``~`` (NOT)."""

    fn: Callable[[CashFlow], bool]
    description: str = "predicate"

    def __call__(self, cashflow: CashFlow) -> bool:
        return bool(self.fn(cashflow))

    def __and__(self, other: CashFlowPredicate) -> CashFlowPredicate:
        if not isinstance(other, CashFlowPredicate):
            return NotImplemented
        return CashFlowPredicate(
            fn=lambda cf: self.fn(cf) and other.fn(cf),
            description=f"({self.description} AND {other.description})",
        )

    def __or__(self, other: CashFlowPredicate) -> CashFlowPredicate:
        if not isinstance(other, CashFlowPredicate):
            return NotImplemented
        return CashFlowPredicate(
            fn=lambda cf: self.fn(cf) or other.fn(cf),
            description=f"({self.description} OR {other.description})",
        )

    def __invert__(self) -> CashFlowPredicate:
        return CashFlowPredicate(
            fn=lambda cf: not self.fn(cf),
            description=f"(NOT {self.description})",
        )


def by_currency(*currencies: CurrencyCode | str) -> CashFlowPredicate:
    allowed = frozenset(CurrencyCode(str(c)) for c in currencies)
    return CashFlowPredicate(fn=lambda cf: cf.currency in allowed, description=f"currency in {sorted(allowed)}")


def by_instrument(*instrument_ids: InstrumentId | str) -> CashFlowPredicate:
    allowed = frozenset(InstrumentId(str(i)) for i in instrument_ids)
    return CashFlowPredicate(fn=lambda cf: cf.instrument_id in allowed, description=f"instrument in {sorted(allowed)}")


def by_cashflow_type(*types: CashFlowType | CustomCashFlowType | str) -> CashFlowPredicate:
    allowed = frozenset(t.value if isinstance(t, (CashFlowType, CustomCashFlowType)) else str(t) for t in types)
    return CashFlowPredicate(fn=lambda cf: cf.cashflow_type.value in allowed, description=f"type in {sorted(allowed)}")


def by_category(*categories: CashFlowCategory | str) -> CashFlowPredicate:
    allowed = frozenset(c if isinstance(c, CashFlowCategory) else CashFlowCategory(str(c)) for c in categories)
    return CashFlowPredicate(fn=lambda cf: cf.category in allowed, description=f"category in {sorted(c.value for c in allowed)}")


def by_economic_purpose(*purposes: EconomicPurpose | str) -> CashFlowPredicate:
    allowed = frozenset(p if isinstance(p, EconomicPurpose) else EconomicPurpose(str(p)) for p in purposes)
    return CashFlowPredicate(fn=lambda cf: cf.economic_purpose in allowed, description="economic_purpose")


def by_status(*statuses: CashFlowStatus | str) -> CashFlowPredicate:
    allowed = frozenset(s if isinstance(s, CashFlowStatus) else CashFlowStatus(str(s)) for s in statuses)
    return CashFlowPredicate(fn=lambda cf: cf.status in allowed, description="status")


def by_direction(direction: CashFlowDirection | str) -> CashFlowPredicate:
    d = direction if isinstance(direction, CashFlowDirection) else CashFlowDirection(str(direction))
    return CashFlowPredicate(fn=lambda cf: cf.direction is d, description=f"direction == {d.value}")


def by_counterparty(party: PartyReference | str) -> CashFlowPredicate:
    pid = party.party_id if isinstance(party, PartyReference) else str(party)
    return CashFlowPredicate(
        fn=lambda cf: (cf.payer is not None and cf.payer.party_id == pid)
        or (cf.receiver is not None and cf.receiver.party_id == pid),
        description=f"party == {pid}",
    )


def by_agreement(agreement_id: AgreementId | str) -> CashFlowPredicate:
    aid = agreement_id if isinstance(agreement_id, AgreementId) else AgreementId(str(agreement_id))
    return CashFlowPredicate(
        fn=lambda cf: cf.metadata.agreement_reference is not None and cf.metadata.agreement_reference.agreement_id == aid,
        description=f"agreement == {aid}",
    )


def by_commodity(*commodity_ids: CommodityId | str) -> CashFlowPredicate:
    allowed = frozenset(CommodityId(str(c)) for c in commodity_ids)
    return CashFlowPredicate(
        fn=lambda cf: cf.metadata.commodity_id is not None and cf.metadata.commodity_id in allowed,
        description="commodity",
    )


def by_date_range(start_date: date | None = None, end_date: date | None = None, *, inclusive: bool = True) -> CashFlowPredicate:
    def _match(cf: CashFlow) -> bool:
        d = cf.effective_payment_date
        if d is None:
            return False
        if start_date is not None and (d < start_date if inclusive else d <= start_date):
            return False
        if end_date is not None and (d > end_date if inclusive else d >= end_date):
            return False
        return True

    return CashFlowPredicate(fn=_match, description=f"date in [{start_date}, {end_date}]")


def is_determined() -> CashFlowPredicate:
    return CashFlowPredicate(fn=is_determined_obligation, description="is_determined")


def is_projected() -> CashFlowPredicate:
    return CashFlowPredicate(
        fn=lambda cf: cf.amount.certainty in _PROJECTED or cf.status in {CashFlowStatus.PROJECTED, CashFlowStatus.INDICATIVE},
        description="is_projected",
    )


def is_unresolved() -> CashFlowPredicate:
    return CashFlowPredicate(
        fn=lambda cf: cf.amount.certainty in _UNRESOLVED or cf.status is CashFlowStatus.UNRESOLVED,
        description="is_unresolved",
    )


def is_outstanding() -> CashFlowPredicate:
    return CashFlowPredicate(
        fn=lambda cf: cf.status not in _TERMINAL
        and not (cf.state is not None and cf.state.payment_status is PaymentStatus.PAID)
        and not cf.amount.is_zero,
        description="is_outstanding",
    )


def is_overdue(as_of_date: date) -> CashFlowPredicate:
    def _match(cf: CashFlow) -> bool:
        if cf.status in _TERMINAL:
            return False
        pstatus = cf.state.payment_status if cf.state is not None else PaymentStatus.UNPAID
        out_amt = cf.amount.value if (cf.amount.has_value and cf.amount.value is not None) else None
        return (
            derive_due_status(
                evaluation_at=as_of_date,
                payment_deadline=cf.effective_payment_date,
                outstanding_amount=out_amt,
                payment_status=pstatus,
            )
            is DueStatus.OVERDUE
        )

    return CashFlowPredicate(fn=_match, description=f"overdue({as_of_date.isoformat()})")


def amount_at_least(threshold: Decimal | int | str) -> CashFlowPredicate:
    th = _exact_decimal(threshold, "threshold")
    return CashFlowPredicate(
        fn=lambda cf: cf.amount.has_value and cf.amount.value is not None and cf.amount.value >= th,
        description=f"amount >= {th}",
    )


def amount_at_most(threshold: Decimal | int | str) -> CashFlowPredicate:
    th = _exact_decimal(threshold, "threshold")
    return CashFlowPredicate(
        fn=lambda cf: cf.amount.has_value and cf.amount.value is not None and cf.amount.value <= th,
        description=f"amount <= {th}",
    )


def has_tag(tag: str) -> CashFlowPredicate:
    return CashFlowPredicate(fn=lambda cf: tag in cf.metadata.tags, description=f"tag:{tag}")


def has_attribute(key: str, value: Any = None, *, check_value: bool = False) -> CashFlowPredicate:
    def _match(cf: CashFlow) -> bool:
        if key not in cf.metadata.attributes:
            return False
        if check_value:
            return cf.metadata.attributes[key] == value
        return True

    return CashFlowPredicate(fn=_match, description=f"attr:{key}")
