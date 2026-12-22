"""One settlement determination, with the amount it was calculated from.

A :class:`ForwardSettlement` is the forward package's record of a single
monetary outcome: a final or periodic settlement, a provisional payment, a
correction, a delivery payment or an early-termination amount. It keeps the
amount as originally calculated, the currency conversion applied (if any)
and the amount actually due, so nothing is lost when one replaces another.

Amounts are signed from the contract holder's side: positive is receivable
by ``perspective``, negative is payable to ``counterparty``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from ...base.types import InstrumentObligation
from ...cashflows.base import CashFlow
from ...cashflows.money import Money
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..references import PartyReference

__all__ = ["ForwardSettlement", "SettlementKind", "SettlementStatus", "holder_parties"]


class SettlementKind(StrEnum):
    FINAL = "final"
    PERIODIC = "periodic"
    INTERIM = "interim"
    PROVISIONAL = "provisional"
    FINAL_ADJUSTMENT = "final_adjustment"
    CORRECTION = "correction"
    EARLY_TERMINATION = "early_termination"
    DELIVERY_PAYMENT = "delivery_payment"
    ADVANCE = "advance"


class SettlementStatus(StrEnum):
    UNRESOLVED = "unresolved"
    PROVISIONAL = "provisional"
    FINAL = "final"


def holder_parties(direction, buyer, seller) -> tuple[PartyReference, PartyReference]:
    """``(perspective, counterparty)`` for the side the contract was written from."""
    for party in (buyer, seller):
        if not isinstance(party, PartyReference):
            raise ForwardValidationError("Supply buyer and seller party references")
    if buyer == seller:
        raise ForwardValidationError("Buyer and seller must differ")
    return (buyer, seller) if str(direction) == "buy" else (seller, buyer)


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardSettlement:
    """``original`` is before conversion; ``amount`` is what is due, in the settlement currency.

    ``conversion`` is a :class:`~.multi_currency.ConversionRecord` when the two differ.
    An unresolved settlement has no amount and names what is outstanding; it is never zero.
    """

    settlement_id: str
    kind: SettlementKind
    status: SettlementStatus
    instrument_id: str
    perspective: PartyReference
    counterparty: PartyReference
    amount: Money | None = None
    original: Money | None = None
    conversion: object | None = None
    payment_date: date | None = None
    period_id: str | None = None
    supersedes: str | None = None
    outstanding: tuple[str, ...] = ()
    cashflows: tuple[CashFlow, ...] = ()
    obligations: tuple[InstrumentObligation, ...] = ()
    determination: object | None = field(default=None, compare=False, repr=False)

    def __post_init__(self):
        object.__setattr__(self, "settlement_id", _text(self.settlement_id, "settlement_id"))
        object.__setattr__(self, "kind", SettlementKind(self.kind))
        object.__setattr__(self, "status", SettlementStatus(self.status))
        object.__setattr__(self, "outstanding", tuple(self.outstanding))
        object.__setattr__(self, "cashflows", tuple(self.cashflows))
        object.__setattr__(self, "obligations", tuple(self.obligations))
        for name in ("amount", "original"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, Money):
                raise ForwardValidationError(f"{name} must be Money")
        if self.status is SettlementStatus.UNRESOLVED:
            if self.amount is not None or not self.outstanding:
                raise ForwardValidationError("An unresolved settlement names its missing inputs and has no amount")
        elif self.amount is None:
            raise ForwardValidationError("A determined settlement needs an amount")
        if self.original is None and self.amount is not None:
            object.__setattr__(self, "original", self.amount)
        if self.conversion is None and self.amount is not None and self.original.currency != self.amount.currency:
            raise ForwardValidationError("A change of currency must keep its conversion record")
        if not all(isinstance(flow, CashFlow) for flow in self.cashflows):
            raise ForwardValidationError("Invalid cashflows")
        if not all(isinstance(o, InstrumentObligation) for o in self.obligations):
            raise ForwardValidationError("Invalid obligations")

    @property
    def is_resolved(self) -> bool:
        return self.status is not SettlementStatus.UNRESOLVED

    @property
    def is_final(self) -> bool:
        return self.status is SettlementStatus.FINAL
