"""Supplied netting statements, reconciled against the swap's own netting groups.

A counterparty, clearing house or settlement platform may send its own view
of a net payment: the date, currency, parties, net amount and the leg
amounts it contains. :func:`reconcile_statement` compares that statement
with the netting group Commodex built and lists every difference. It never
changes either side: a difference is for the parties to resolve.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ..exceptions import InvalidSwapPaymentError

__all__ = ["NettingStatement", "StatementDifference", "StatementLine", "reconcile_statement"]


@dataclass(frozen=True, slots=True, kw_only=True)
class StatementLine:
    leg_id: str
    period_id: str
    amount: Decimal  # signed for the statement's first party, as in a netting group


@dataclass(frozen=True, slots=True, kw_only=True)
class NettingStatement:
    statement_id: str
    instrument_id: str
    payment_date: date
    currency: str
    parties: tuple[str, str]
    payer: str
    receiver: str
    net_amount: Decimal  # paid by ``payer`` to ``receiver``; never negative
    received_at: datetime
    source: str
    lines: tuple[StatementLine, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "parties", tuple(sorted(self.parties)))
        if {self.payer, self.receiver} != set(self.parties) or self.payer == self.receiver:
            raise InvalidSwapPaymentError("A statement's payer and receiver are its two parties")
        if self.net_amount < 0:
            raise InvalidSwapPaymentError("A statement's net amount is paid by its payer and is never negative")
        if self.received_at.utcoffset() is None:
            raise InvalidSwapPaymentError("received_at needs a UTC offset")


@dataclass(frozen=True, slots=True, kw_only=True)
class StatementDifference:
    field: str  # "group", "status", "net_amount", "direction", "line", "missing_line", "extra_line"
    statement: str
    ours: str


def _group_for(statement: NettingStatement, groups: Iterable):
    for group in groups:
        key = group.key
        if (key.payment_date, key.currency, tuple(key.parties)) == (statement.payment_date, statement.currency,
                                                                  statement.parties):
            return group
    return None


def reconcile_statement(statement: NettingStatement, groups: Iterable) -> tuple[StatementDifference, ...]:
    """Every difference between ``statement`` and the matching netting group; empty when they agree."""
    group = _group_for(statement, groups)
    if group is None:
        return (StatementDifference(field="group", statement=f"{statement.payment_date} {statement.currency}",
                                    ours="no netting group"),)
    differences = []
    if not group.payable:
        differences.append(StatementDifference(field="status", statement="payable", ours=group.status.value))
    payment = group.payments[0] if group.payable and len(group.payments) == 1 else None
    if payment is not None:
        if payment.amount != statement.net_amount:
            differences.append(StatementDifference(field="net_amount", statement=str(statement.net_amount),
                                                   ours=str(payment.amount)))
        if (payment.payer, payment.receiver) != (statement.payer, statement.receiver) and payment.amount:
            differences.append(StatementDifference(field="direction", statement=f"{statement.payer}->"
                                                   f"{statement.receiver}", ours=f"{payment.payer}->{payment.receiver}"))
    ours = {(line.leg_id, line.period_id): line.amount for line in group.lines}
    theirs = {(line.leg_id, line.period_id): line.amount for line in statement.lines}
    for key in sorted(set(ours) | set(theirs)):
        label = "/".join(key)
        if key not in theirs:
            differences.append(StatementDifference(field="missing_line", statement="-", ours=label))
        elif key not in ours:
            differences.append(StatementDifference(field="extra_line", statement=label, ours="-"))
        elif ours[key] != theirs[key]:
            differences.append(StatementDifference(field="line", statement=f"{label} {theirs[key]}",
                                                   ours=f"{label} {ours[key]}"))
    return tuple(differences)
