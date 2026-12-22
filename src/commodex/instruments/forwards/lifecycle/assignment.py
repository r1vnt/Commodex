"""Assignment and counterparty changes, recorded from supplied legal outcomes.

A :class:`CounterpartyTransfer` keeps the original instrument and trade
identity, the previous and replacement counterparties, the effective date,
the portion transferred, the obligations retained, any replacement
instrument and the consent records. Whether the transfer is legally valid is
not decided here: the caller supplies the outcome, and only a transfer
supplied as effective changes who the counterparty is.

Assignment moves the contract's rights (and, where agreed, obligations) to a
new party under the same instrument. Novation (see :mod:`.novation`)
extinguishes the original contract and replaces it with a new one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..references import PartyReference
from .definitions import ForwardEventType, forward_event

__all__ = [
    "ConsentRecord",
    "CounterpartyTransfer",
    "LegalOutcome",
    "TransferKind",
    "assignment",
    "counterparty_on",
]


class TransferKind(StrEnum):
    ASSIGNMENT = "assignment"
    NOVATION = "novation"
    COUNTERPARTY_CHANGE = "counterparty_change"


class LegalOutcome(StrEnum):
    """Supplied by the caller from the legal or contractual process."""

    PENDING = "pending"
    EFFECTIVE = "effective"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConsentRecord:
    party: PartyReference
    given_at: datetime
    reference: str
    consented: bool = True

    def __post_init__(self):
        object.__setattr__(self, "reference", _text(self.reference, "reference"))
        if not isinstance(self.given_at, datetime) or self.given_at.tzinfo is None:
            raise ForwardValidationError("given_at must be a timezone-aware datetime")


_EVENT = {
    TransferKind.ASSIGNMENT: ForwardEventType.CONTRACT_ASSIGNMENT,
    TransferKind.NOVATION: ForwardEventType.NOVATION,
    TransferKind.COUNTERPARTY_CHANGE: ForwardEventType.COUNTERPARTY_CHANGE,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class CounterpartyTransfer:
    transfer_id: str
    kind: TransferKind
    original_instrument_id: str
    original_trade_id: str
    previous_counterparty: PartyReference
    replacement_counterparty: PartyReference
    remaining_party: PartyReference
    effective_date: date
    recorded_at: datetime
    outcome: LegalOutcome
    transferred_fraction: Decimal = Decimal(1)
    transferred_obligation_ids: tuple[str, ...] = ()
    retained_obligation_ids: tuple[str, ...] = ()
    replacement_instrument_id: str | None = None
    consents: tuple[ConsentRecord, ...] = ()

    def __post_init__(self):
        for name in ("transfer_id", "original_instrument_id", "original_trade_id"):
            object.__setattr__(self, name, _text(str(getattr(self, name)), name))
        object.__setattr__(self, "kind", TransferKind(self.kind))
        object.__setattr__(self, "outcome", LegalOutcome(self.outcome))
        parties = (self.previous_counterparty, self.replacement_counterparty, self.remaining_party)
        if not all(isinstance(p, PartyReference) for p in parties) or len(set(parties)) != 3:
            raise ForwardValidationError("Name three distinct parties: previous, replacement and remaining")
        if type(self.effective_date) is not date:
            raise ForwardValidationError("effective_date must be a date")
        if not isinstance(self.recorded_at, datetime) or self.recorded_at.tzinfo is None:
            raise ForwardValidationError("recorded_at must be a timezone-aware datetime")
        fraction = _exact_decimal(self.transferred_fraction, "transferred_fraction")
        if not 0 < fraction <= 1:
            raise ForwardValidationError("The transferred portion must be above zero and at most one")
        object.__setattr__(self, "transferred_fraction", fraction)
        moved, kept = tuple(self.transferred_obligation_ids), tuple(self.retained_obligation_ids)
        if set(moved) & set(kept):
            raise ForwardValidationError("An obligation is either transferred or retained, not both")
        object.__setattr__(self, "transferred_obligation_ids", moved)
        object.__setattr__(self, "retained_obligation_ids", kept)
        consents = tuple(self.consents)
        if not all(isinstance(c, ConsentRecord) for c in consents):
            raise ForwardValidationError("Invalid consent records")
        object.__setattr__(self, "consents", consents)
        if self.kind is TransferKind.NOVATION and not self.replacement_instrument_id:
            raise ForwardValidationError("A novation names the replacement instrument")

    @property
    def is_partial(self) -> bool:
        return self.transferred_fraction < 1

    @property
    def is_effective(self) -> bool:
        return self.outcome is LegalOutcome.EFFECTIVE

    def consent_from(self, party: PartyReference) -> ConsentRecord | None:
        """The latest consent record from ``party``, as supplied. Its sufficiency is not judged here."""
        mine = [c for c in self.consents if c.party == party]
        return max(mine, key=lambda c: c.given_at) if mine else None

    def event(self):
        status = {"effective": "occurred", "pending": "pending", "rejected": "failed"}[self.outcome.value]
        payload = {
            "transfer_id": self.transfer_id, "trade_id": self.original_trade_id, "outcome": self.outcome.value,
            "previous": self.previous_counterparty.party_id, "replacement": self.replacement_counterparty.party_id,
            "fraction": str(self.transferred_fraction), "retained": ",".join(self.retained_obligation_ids),
        }
        if self.replacement_instrument_id:
            payload["replacement_instrument_id"] = self.replacement_instrument_id
        return forward_event(_EVENT[self.kind], event_id=f"{self.original_instrument_id}:transfer:{self.transfer_id}",
                             instrument_id=self.original_instrument_id, status=status,
                             effective_at=self.effective_date, recorded_at=self.recorded_at, payload=payload)


def assignment(**fields) -> CounterpartyTransfer:
    return CounterpartyTransfer(kind=TransferKind.ASSIGNMENT, **fields)


def counterparty_on(original: PartyReference, transfers, *, on: date, remaining_party: PartyReference):
    """Who ``remaining_party`` faces on ``on`` for the transferred portion, after effective full transfers.

    Partial transfers leave the original counterparty in place for the retained
    portion, so they are reported by :meth:`CounterpartyTransfer.is_partial`
    rather than changing the answer here.
    """
    current = original
    for transfer in sorted(transfers, key=lambda t: (t.effective_date, t.recorded_at)):
        if (transfer.is_effective and not transfer.is_partial and transfer.effective_date <= on
                and transfer.remaining_party == remaining_party and transfer.previous_counterparty == current):
            current = transfer.replacement_counterparty
    return current
