"""Supplied lifecycle instructions: amendments, novations, terminations and clearing, as records.

Each instruction holds what an external system (a trade capture platform, a
confirmation service, a clearing house) supplies about a lifecycle event,
and applies it through the lifecycle function that owns the rules. The
instruction never decides whether the event is legally valid: it carries
the supplied outcome, with its identifiers and timestamps kept for
regulatory reporting.

``apply(history, statuses)`` returns what the lifecycle function returns:
a new version history (amendments), a ``(history, NovationRecord)`` pair, a
``TerminationOutcome`` or a ``ClearingResult``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ...base.parties import PartyRole
from ...base.types import PartyReference
from ..exceptions import InvalidSwapAmendmentError
from ..settlement.termination import CloseoutAmount, StraddlingTreatment
from .amendments import PartlyFixedRule, amend_price, amend_volume
from .novation import clear, novate
from .termination import terminate_fully, terminate_partially

__all__ = ["AmendmentInstruction", "AmendmentType", "ClearingInstruction", "NovationInstruction",
           "TerminationInstruction", "TerminationType"]


class AmendmentType(StrEnum):
    PRICE = "price"
    VOLUME = "volume"


class TerminationType(StrEnum):
    PARTIAL = "partial"
    FULL = "full"


def _aware(value: datetime, what: str) -> None:
    if value.utcoffset() is None:
        raise InvalidSwapAmendmentError(f"{what} needs a UTC offset")


@dataclass(frozen=True, slots=True, kw_only=True)
class AmendmentInstruction:
    """A new fixed price, or new quantities, for periods from ``effective_date``."""

    amendment_id: str
    amendment_type: AmendmentType
    effective_date: date
    recorded_at: datetime
    leg_id: str | None = None  # price amendments: the fixed leg
    new_price: Decimal | None = None
    quantity: Decimal | None = None  # volume amendments: one quantity for every amended period
    quantities: Mapping[date, Decimal] = field(default_factory=dict)  # or a quantity per period start
    leg_ids: tuple[str, ...] = ()  # volume amendments: the legs amended (all when empty)
    partly_fixed: PartlyFixedRule | None = None
    description: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "amendment_type", AmendmentType(self.amendment_type))
        object.__setattr__(self, "quantities", MappingProxyType(dict(self.quantities)))
        _aware(self.recorded_at, "recorded_at")
        if self.amendment_type is AmendmentType.PRICE and (self.leg_id is None or self.new_price is None):
            raise InvalidSwapAmendmentError("A price amendment names the fixed leg and the new price")
        if self.amendment_type is AmendmentType.VOLUME and (self.quantity is None) == (not self.quantities):
            raise InvalidSwapAmendmentError("A volume amendment states one quantity or a quantity per period")

    def apply(self, history, statuses):
        common = {"effective_date": self.effective_date, "recorded_at": self.recorded_at,
                  "amendment_id": self.amendment_id, "partly_fixed": self.partly_fixed,
                  "description": self.description}
        if self.amendment_type is AmendmentType.PRICE:
            return amend_price(history, statuses, leg_id=self.leg_id, new_price=self.new_price, **common)
        return amend_volume(history, statuses, quantity=self.quantity, quantities=dict(self.quantities) or None,
                            leg_ids=self.leg_ids or None, **common)


@dataclass(frozen=True, slots=True, kw_only=True)
class NovationInstruction:
    """The party in ``role`` is replaced by ``incoming`` from ``effective_date``, with the consents supplied."""

    novation_id: str
    role: PartyRole
    incoming: PartyReference
    effective_date: date
    recorded_at: datetime
    consent_references: tuple[str, ...] = ()
    new_trade_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "role", PartyRole(self.role))
        _aware(self.recorded_at, "recorded_at")

    def apply(self, history, statuses: Sequence, *, trade=None):
        return novate(history, statuses, role=self.role, incoming=self.incoming, effective_date=self.effective_date,
                      recorded_at=self.recorded_at, novation_id=self.novation_id, trade=trade,
                      consent_references=self.consent_references, new_trade_id=self.new_trade_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminationInstruction:
    """A partial (a fraction of remaining volume) or full termination, with the supplied closeout amount."""

    amendment_id: str
    termination_type: TerminationType
    effective_date: date
    recorded_at: datetime
    fraction: Decimal | None = None  # partial terminations
    termination_amount: CloseoutAmount | None = None
    straddling: StraddlingTreatment = StraddlingTreatment.IN_CLOSEOUT  # full terminations
    partly_fixed: PartlyFixedRule | None = None  # partial terminations
    description: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "termination_type", TerminationType(self.termination_type))
        object.__setattr__(self, "straddling", StraddlingTreatment(self.straddling))
        _aware(self.recorded_at, "recorded_at")
        if (self.termination_type is TerminationType.PARTIAL) != (self.fraction is not None):
            raise InvalidSwapAmendmentError("A partial termination, and only a partial one, states the fraction")

    def apply(self, history, statuses: Sequence, *, trade=None):
        if self.termination_type is TerminationType.PARTIAL:
            return terminate_partially(history, statuses, fraction=self.fraction, effective_date=self.effective_date,
                                       recorded_at=self.recorded_at, amendment_id=self.amendment_id,
                                       termination_amount=self.termination_amount, trade=trade,
                                       partly_fixed=self.partly_fixed, description=self.description)
        return terminate_fully(history, statuses, termination_date=self.effective_date, recorded_at=self.recorded_at,
                               amendment_id=self.amendment_id, termination_amount=self.termination_amount,
                               trade=trade, straddling=self.straddling, description=self.description)


@dataclass(frozen=True, slots=True, kw_only=True)
class ClearingInstruction:
    """A clearing house's acceptance of a bilateral swap: two cleared swaps replace it from ``effective_date``."""

    clearing_id: str
    clearing_house: PartyReference
    effective_date: date
    recorded_at: datetime
    cleared_instrument_ids: tuple[str, str] | None = None

    def __post_init__(self):
        _aware(self.recorded_at, "recorded_at")

    def apply(self, history, statuses: Sequence, *, trade=None):
        return clear(history, statuses, clearing_house=self.clearing_house, effective_date=self.effective_date,
                     recorded_at=self.recorded_at, clearing_id=self.clearing_id, trade=trade,
                     cleared_instrument_ids=self.cleared_instrument_ids)
