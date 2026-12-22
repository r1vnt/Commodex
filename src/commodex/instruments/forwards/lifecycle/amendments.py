"""Versioned contract terms and amendments.

:class:`ContractTermsRecord` keeps the original terms and every amended
version, each with the date it takes effect and the time it was recorded, so
terms can be read as they stood on any date and as known at any time.

An amendment states what it changes: the quantities, the affected delivery
periods and legs, the obligations it supersedes and the ones that replace
them, and any resulting settlement adjustments. Amendments apply only to
outstanding periods. A period or obligation that has already been settled
is changed only when the amendment is explicitly a correction and carries
the correcting adjustment; it is never regenerated silently.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum

from ...base.types import InstrumentObligation
from ...lifecycle.amendments import Amendment, AmendmentKind
from ...specifications.identifiers import _text
from ..base import ForwardInstrument
from ..exceptions import ForwardValidationError
from ..quantities.adjustments import QuantityAmendment
from ..settlement.records import ForwardSettlement
from .definitions import ForwardEventType, forward_event

__all__ = [
    "ContractTermsRecord",
    "ForwardAmendment",
    "ForwardAmendmentKind",
    "TermsVersion",
]


class ForwardAmendmentKind(StrEnum):
    QUANTITY = "quantity"
    PRICE = "price"
    PERIOD = "period"
    TERMS = "terms"


_EVENT = {
    ForwardAmendmentKind.QUANTITY: ForwardEventType.QUANTITY_AMENDMENT,
    ForwardAmendmentKind.PRICE: ForwardEventType.PRICE_AMENDMENT,
    ForwardAmendmentKind.PERIOD: ForwardEventType.PERIOD_AMENDMENT,
    ForwardAmendmentKind.TERMS: ForwardEventType.TERMS_AMENDMENT,
}

_SHARED = {
    ForwardAmendmentKind.QUANTITY: AmendmentKind.QUANTITY_CHANGE,
    ForwardAmendmentKind.PERIOD: AmendmentKind.DELIVERY_CHANGE,
}


def _aware(value, name):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value


def _texts(values, name):
    if isinstance(values, str):
        raise ForwardValidationError(f"{name} must be a collection")
    items = tuple(_text(v, name) for v in values)
    if len(items) != len(set(items)):
        raise ForwardValidationError(f"Duplicate {name}")
    return items


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardAmendment:
    amendment_id: str
    kind: ForwardAmendmentKind
    reason: str
    effective_date: date
    recorded_at: datetime
    amended_terms: ForwardInstrument
    affected_periods: tuple[str, ...] = ()
    affected_legs: tuple[str, ...] = ()
    quantities: tuple[QuantityAmendment, ...] = ()
    superseded_obligation_ids: tuple[str, ...] = ()
    replacement_obligations: tuple[InstrumentObligation, ...] = ()
    adjustments: tuple[ForwardSettlement, ...] = ()
    correction: bool = False

    def __post_init__(self):
        object.__setattr__(self, "amendment_id", _text(self.amendment_id, "amendment_id"))
        object.__setattr__(self, "kind", ForwardAmendmentKind(self.kind))
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        if type(self.effective_date) is not date:
            raise ForwardValidationError("effective_date must be a date")
        _aware(self.recorded_at, "recorded_at")
        if not isinstance(self.amended_terms, ForwardInstrument):
            raise ForwardValidationError("Supply the amended forward terms")
        for name in ("affected_periods", "affected_legs", "superseded_obligation_ids"):
            object.__setattr__(self, name, _texts(getattr(self, name), name))
        for name, kind in (("quantities", QuantityAmendment), ("replacement_obligations", InstrumentObligation),
                           ("adjustments", ForwardSettlement)):
            values = tuple(getattr(self, name))
            if not all(isinstance(v, kind) for v in values):
                raise ForwardValidationError(f"Invalid {name}")
            object.__setattr__(self, name, values)
        if not self.affected_periods and not self.affected_legs:
            raise ForwardValidationError("An amendment names the delivery periods or legs it affects")
        for q in self.quantities:
            if q.period not in self.affected_periods:
                raise ForwardValidationError(f"Quantity change for {q.period}, which the amendment does not affect")
        replacing = {o.obligation_id for o in self.replacement_obligations}
        if len(replacing) != len(self.replacement_obligations):
            raise ForwardValidationError("Duplicate replacement obligation")
        if replacing & set(self.superseded_obligation_ids):
            raise ForwardValidationError("A replacement obligation needs a new id")
        if self.correction and not self.adjustments:
            raise ForwardValidationError("A correction carries the adjustment it makes to settled amounts")

    def event(self, *, event_id: str | None = None):
        key = str(self.amended_terms.instrument_id)
        return forward_event(
            _EVENT[self.kind], event_id=event_id or f"{key}:amendment:{self.amendment_id}", instrument_id=key,
            effective_at=self.effective_date, recorded_at=self.recorded_at,
            payload={"amendment_id": self.amendment_id, "reason": self.reason, "correction": self.correction,
                     "periods": ",".join(self.affected_periods), "legs": ",".join(self.affected_legs),
                     "version": str(self.amended_terms.version),
                     "superseded": ",".join(self.superseded_obligation_ids),
                     "replacements": ",".join(o.obligation_id for o in self.replacement_obligations)},
        )

    def to_lifecycle_amendment(self, event_ids, *, new_dates=None, expected_version=None) -> Amendment:
        """The shared lifecycle amendment, for re-dating events in a lifecycle schedule."""
        kind = AmendmentKind.CORRECTION if self.correction else _SHARED.get(self.kind)
        if kind is None:
            raise ForwardValidationError(f"{self.kind.value} amendments do not change lifecycle event dates")
        return Amendment(amendment_id=self.amendment_id, kind=kind, reason=self.reason, event_ids=tuple(event_ids),
                         new_dates=new_dates or {}, expected_version=expected_version,
                         effective_at=self.effective_date, recorded_at=self.recorded_at,
                         changes={"periods": self.affected_periods, "legs": self.affected_legs})


@dataclass(frozen=True, slots=True)
class TermsVersion:
    version_id: str
    terms: ForwardInstrument
    effective_date: date
    recorded_at: datetime
    amendment: ForwardAmendment | None = None


@dataclass(frozen=True, slots=True)
class ContractTermsRecord:
    """The original terms and every amendment, oldest first. Nothing is overwritten."""

    versions: tuple[TermsVersion, ...]

    @classmethod
    def open(cls, terms: ForwardInstrument, *, recorded_at: datetime) -> ContractTermsRecord:
        if not isinstance(terms, ForwardInstrument):
            raise ForwardValidationError("Supply the original forward terms")
        start = terms.effective_date or terms.trade_date
        return cls((TermsVersion(str(terms.version), terms, start, _aware(recorded_at, "recorded_at")),))

    @property
    def original(self) -> ForwardInstrument:
        return self.versions[0].terms

    @property
    def current(self) -> ForwardInstrument:
        return self.versions[-1].terms

    @property
    def amendments(self) -> tuple[ForwardAmendment, ...]:
        return tuple(v.amendment for v in self.versions[1:])

    def amend(self, amendment: ForwardAmendment, *, settled_periods=(), settled_obligation_ids=()) -> ContractTermsRecord:
        """Add a version. ``settled_*`` are the periods and obligations already settled or delivered."""
        if not isinstance(amendment, ForwardAmendment):
            raise ForwardValidationError("Supply a forward amendment")
        terms, last = amendment.amended_terms, self.versions[-1]
        if terms.instrument_id != self.original.instrument_id:
            raise ForwardValidationError("An amendment cannot change the instrument identity")
        if str(terms.version) in {v.version_id for v in self.versions}:
            raise ForwardValidationError("The amended terms need a new version")
        if any(a.amendment_id == amendment.amendment_id for a in self.amendments):
            raise ForwardValidationError("Duplicate amendment id")
        if amendment.recorded_at < last.recorded_at:
            raise ForwardValidationError("Amendments are recorded in order")
        if amendment.effective_date < self.versions[0].effective_date:
            raise ForwardValidationError("An amendment cannot take effect before the contract")
        settled = set(settled_periods) & set(amendment.affected_periods)
        settled |= set(settled_obligation_ids) & set(amendment.superseded_obligation_ids)
        if settled and not amendment.correction:
            raise ForwardValidationError(
                f"Already settled: {sorted(settled)}. Only outstanding periods can be amended unless the "
                "amendment is explicitly a correction")
        version = TermsVersion(str(terms.version), terms, amendment.effective_date, amendment.recorded_at, amendment)
        return replace(self, versions=(*self.versions, version))

    def terms_as_of(self, on: date, *, known_at: datetime | None = None) -> ForwardInstrument:
        """Terms in effect on ``on``, using only amendments recorded by ``known_at``."""
        candidates = [v for v in self.versions
                      if v.effective_date <= on and (known_at is None or v.recorded_at <= known_at)]
        if not candidates:
            raise ForwardValidationError("The contract was not in effect on that date")
        # The latest-recorded version effective by ``on`` wins: a later amendment can
        # restate terms from an earlier effective date.
        return max(candidates, key=lambda v: (v.recorded_at, v.effective_date)).terms

    def obligations_in_force(self, initial=()) -> tuple[InstrumentObligation, ...]:
        """Start from ``initial`` and apply each amendment's superseded and replacement obligations."""
        current = {o.obligation_id: o for o in initial}
        for amendment in self.amendments:
            for key in amendment.superseded_obligation_ids:
                if key not in current:
                    raise ForwardValidationError(f"{amendment.amendment_id} supersedes unknown obligation {key}")
                del current[key]
            for obligation in amendment.replacement_obligations:
                if obligation.obligation_id in current:
                    raise ForwardValidationError(f"Obligation {obligation.obligation_id} already exists")
                current[obligation.obligation_id] = obligation
        return tuple(current.values())

    def superseded(self) -> tuple[str, ...]:
        return tuple(key for a in self.amendments for key in a.superseded_obligation_ids)

    def events(self):
        return tuple(a.event() for a in self.amendments)
