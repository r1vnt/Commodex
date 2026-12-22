"""Closeout and early termination of a forward.

A closeout payment is an amount the parties agreed, or one determined
externally under the contract (by a calculation agent, or from replacement
transactions). It is a different object from a mark-to-market valuation: a
:class:`MarkToMarket` is information only and is refused as a closeout amount.

The closeout settles the termination amount together with any unpaid
contractual amounts. Components are combined into one payment per currency
only under a supplied netting agreement; otherwise each pays gross.
Outstanding deliveries are either extinguished by the closeout or kept, and a
partial closeout records the terminated quantity as a ledger amendment.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ...cashflows.derivatives.closeout import (
    CloseoutComponentKind,
    CloseoutComponentSpec,
    CloseoutSpec,
    build_closeout_cashflows,
)
from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..delivery.failures import extinguish
from ..delivery.physical import ForwardDelivery
from ..exceptions import ForwardValidationError
from ..quantities.adjustments import QuantityAmendment, QuantityAmendmentKind
from ..quantities.fixed import QuantityAmount
from .records import holder_parties

__all__ = [
    "CloseoutAmount",
    "CloseoutBasis",
    "CloseoutResult",
    "DeliveryTreatment",
    "ForwardCloseout",
    "MarkToMarket",
    "OutstandingPayment",
    "close_out",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class MarkToMarket:
    """A valuation at a point in time. Never a payment."""

    valuation_id: str
    amount: Money
    as_of: datetime
    provider: str

    is_payment = False


class CloseoutBasis(StrEnum):
    AGREED = "agreed"
    EXTERNALLY_DETERMINED = "externally_determined"
    REPLACEMENT = "replacement"


@dataclass(frozen=True, slots=True, kw_only=True)
class CloseoutAmount:
    """A termination amount, signed from the contract holder's side (positive is received)."""

    amount_id: str
    basis: CloseoutBasis
    amount: Money
    determined_by: str
    determined_at: datetime
    replacement_transaction_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if isinstance(self.amount, MarkToMarket):
            raise ForwardValidationError("A mark-to-market valuation is not a closeout payment")
        if not isinstance(self.amount, Money):
            raise ForwardValidationError("A closeout amount is Money")
        object.__setattr__(self, "amount_id", _text(self.amount_id, "amount_id"))
        object.__setattr__(self, "basis", CloseoutBasis(self.basis))
        object.__setattr__(self, "determined_by", _text(self.determined_by, "determined_by"))
        ids = tuple(_text(i, "replacement transaction id") for i in self.replacement_transaction_ids)
        if self.basis is CloseoutBasis.REPLACEMENT and not ids:
            raise ForwardValidationError("A replacement-based amount names its replacement transactions")
        object.__setattr__(self, "replacement_transaction_ids", ids)
        if not isinstance(self.determined_at, datetime) or self.determined_at.tzinfo is None:
            raise ForwardValidationError("determined_at must be a timezone-aware datetime")


@dataclass(frozen=True, slots=True, kw_only=True)
class OutstandingPayment:
    """A contractual amount due before the closeout and still unpaid, signed from the holder's side."""

    obligation_id: str
    amount: Money
    due_date: date | None = None

    def __post_init__(self):
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        if not isinstance(self.amount, Money):
            raise ForwardValidationError("An outstanding payment is Money")


class DeliveryTreatment(StrEnum):
    EXTINGUISH = "extinguish"
    RETAIN = "retain"


_KIND = {
    CloseoutBasis.AGREED: CloseoutComponentKind.AGREED_TERMINATION_AMOUNT,
    CloseoutBasis.EXTERNALLY_DETERMINED: CloseoutComponentKind.EARLY_EXIT_SETTLEMENT,
    CloseoutBasis.REPLACEMENT: CloseoutComponentKind.REPLACEMENT_TRANSACTION_VALUATION,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardCloseout:
    """``terminated_fraction`` below one is a partial closeout of ``terminated_quantity``."""

    closeout_id: str
    instrument_id: str
    direction: str
    closeout_date: date
    effective_at: datetime
    payment_date: date | None
    amounts: tuple[CloseoutAmount, ...]
    terminated_fraction: Decimal = Decimal(1)
    terminated_quantity: QuantityAmount | None = None
    outstanding_payments: tuple[OutstandingPayment, ...] = ()
    outstanding_deliveries: tuple[ForwardDelivery, ...] = ()
    delivery_treatment: DeliveryTreatment = DeliveryTreatment.EXTINGUISH
    netting_agreement: object | None = None

    def __post_init__(self):
        object.__setattr__(self, "closeout_id", _text(self.closeout_id, "closeout_id"))
        object.__setattr__(self, "delivery_treatment", DeliveryTreatment(self.delivery_treatment))
        fraction = _exact_decimal(self.terminated_fraction, "terminated_fraction")
        if not 0 < fraction <= 1:
            raise ForwardValidationError("The terminated fraction must be above zero and at most one")
        object.__setattr__(self, "terminated_fraction", fraction)
        for name, kind in (("amounts", CloseoutAmount), ("outstanding_payments", OutstandingPayment),
                           ("outstanding_deliveries", ForwardDelivery)):
            values = tuple(getattr(self, name))
            if not all(isinstance(v, kind) for v in values):
                raise ForwardValidationError(f"Invalid {name}")
            object.__setattr__(self, name, values)
        if not self.amounts:
            raise ForwardValidationError("A closeout needs its termination amount")
        ids = [a.amount_id for a in self.amounts] + [p.obligation_id for p in self.outstanding_payments]
        if len(ids) != len(set(ids)):
            raise ForwardValidationError("Duplicate closeout component")
        if self.is_partial:
            if self.terminated_quantity is None:
                raise ForwardValidationError("A partial closeout states the terminated quantity")
            if self.delivery_treatment is DeliveryTreatment.EXTINGUISH and self.outstanding_deliveries:
                raise ForwardValidationError("A partial closeout keeps its deliveries; the amendment reduces them")
        if not isinstance(self.effective_at, datetime) or self.effective_at.tzinfo is None:
            raise ForwardValidationError("effective_at must be a timezone-aware datetime")

    @property
    def is_partial(self) -> bool:
        return self.terminated_fraction < 1


@dataclass(frozen=True, slots=True)
class CloseoutResult:
    closeout: ForwardCloseout
    cashflows: tuple
    netted: bool
    amendment: QuantityAmendment | None
    extinguished: tuple[ForwardDelivery, ...]
    retained: tuple[ForwardDelivery, ...]

    @property
    def replacement_transaction_ids(self) -> tuple[str, ...]:
        return tuple(i for a in self.closeout.amounts for i in a.replacement_transaction_ids)


def close_out(closeout: ForwardCloseout, *, buyer, seller, period: str = "total") -> CloseoutResult:
    """Build the closeout payments and settle what happens to outstanding deliveries."""
    if not isinstance(closeout, ForwardCloseout):
        raise ForwardValidationError("Supply a forward closeout")
    perspective, counterparty = holder_parties(closeout.direction, buyer, seller)
    components = [
        CloseoutComponentSpec(
            component_id=a.amount_id,
            kind=CloseoutComponentKind.PARTIAL_TERMINATION if closeout.is_partial else _KIND[a.basis],
            currency=a.amount.currency, signed_amount=a.amount.amount, valuation_provider_id=a.determined_by,
            valuation_timestamp=a.determined_at, terminated_fraction=closeout.terminated_fraction,
        ) for a in closeout.amounts
    ] + [
        CloseoutComponentSpec(component_id=p.obligation_id, kind=CloseoutComponentKind.UNPAID_CONTRACTUAL_AMOUNT,
                              currency=p.amount.currency, signed_amount=p.amount.amount)
        for p in closeout.outstanding_payments
    ]
    netted = closeout.netting_agreement is not None
    flows = build_closeout_cashflows(CloseoutSpec(
        cashflow_id_prefix=closeout.closeout_id, instrument_id=closeout.instrument_id,
        nominal_payer=counterparty, nominal_receiver=perspective, closeout_date=closeout.closeout_date,
        payment_date=closeout.payment_date, components=components, is_partial_termination=closeout.is_partial,
        terminated_fraction=closeout.terminated_fraction, obligation_id=f"{closeout.closeout_id}:payment",
    ), net_by_currency=netted, perspective_party=perspective)
    amendment = None
    if closeout.is_partial:
        amendment = QuantityAmendment(f"{closeout.closeout_id}:amendment", QuantityAmendmentKind.PARTIAL_TERMINATION,
                                      period, closeout.terminated_quantity, closeout.effective_at,
                                      reason=f"closeout {closeout.closeout_id}")
    extinguished, retained = (), closeout.outstanding_deliveries
    if closeout.delivery_treatment is DeliveryTreatment.EXTINGUISH:
        extinguished = tuple(extinguish(d, at=closeout.effective_at, by="close_out",
                                        reason=f"closeout {closeout.closeout_id}")
                             for d in closeout.outstanding_deliveries)
        retained = ()
    return CloseoutResult(closeout, tuple(flows), netted, amendment, extinguished, retained)
