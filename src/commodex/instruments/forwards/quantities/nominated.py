"""Nominated quantities: the quantity set by valid nominations, with every revision kept.

A nomination is known only from its ``submitted_at`` time, so an ``as_of``
view never uses a nomination that had not been received yet. For each
delivery period the latest valid revision submitted before the deadline
wins. Late, out-of-range or (when revisions are not allowed) repeat
nominations are rejected with a reason, and stay in the history.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .fixed import QuantityAmount
from .variable import QuantityRange

__all__ = [
    "NominatedQuantity",
    "Nomination",
    "NominationOutcome",
    "NominationTerms",
    "resolve_nominations",
]


def _aware(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True)
class Nomination:
    """One nomination (or revision) for a delivery period such as a gas day or a month."""

    nomination_id: str
    period: str
    quantity: QuantityAmount
    submitted_at: datetime
    party: str = ""

    def __post_init__(self):
        object.__setattr__(self, "nomination_id", _text(self.nomination_id, "nomination_id"))
        object.__setattr__(self, "period", _text(self.period, "period"))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude < 0:
            raise ForwardValidationError("A nomination needs a non-negative QuantityAmount")
        _aware(self.submitted_at, "submitted_at")


@dataclass(frozen=True, slots=True)
class NominationTerms:
    """Contractual nomination rules.

    ``deadlines`` maps a period to its deadline, or is a callable
    ``period -> datetime``. ``limits`` are the per-period allowed quantities.
    ``party`` restricts who may nominate. With ``allow_revisions=False`` only
    the first valid nomination per period counts.
    """

    deadlines: Mapping[str, datetime] | Callable[[str], datetime]
    limits: QuantityRange | Mapping[str, QuantityRange] | None = None
    party: str | None = None
    allow_revisions: bool = True

    def deadline(self, period: str) -> datetime:
        if callable(self.deadlines):
            value = self.deadlines(period)
        else:
            if period not in self.deadlines:
                raise ForwardValidationError(f"No nomination deadline for period {period!r}")
            value = self.deadlines[period]
        return _aware(value, "deadline")

    def limits_for(self, period: str) -> QuantityRange | None:
        if self.limits is None or isinstance(self.limits, QuantityRange):
            return self.limits
        return self.limits.get(period)


@dataclass(frozen=True, slots=True)
class NominationOutcome:
    nomination: Nomination
    accepted: bool
    reason: str = ""


@dataclass(frozen=True, slots=True)
class NominatedQuantity:
    """The nominated quantity of one period, with all known nominations and their outcomes."""

    period: str
    quantity: QuantityAmount | None
    nomination: Nomination | None
    deadline: datetime
    history: tuple[NominationOutcome, ...] = field(default=())
    deadline_passed: bool = False

    @property
    def is_final(self) -> bool:
        """True when a valid nomination exists and the deadline had passed at ``as_of``."""
        return self.quantity is not None and self.deadline_passed

    @property
    def rejected(self) -> tuple[NominationOutcome, ...]:
        return tuple(o for o in self.history if not o.accepted)


def resolve_nominations(nominations: Iterable[Nomination], terms: NominationTerms, *,
                        as_of: datetime, periods: Iterable[str] = ()) -> dict[str, NominatedQuantity]:
    """The nominated quantity of each period, as known at ``as_of``.

    ``periods`` lists periods to report even with no nomination yet (their
    quantity is ``None``: unresolved, never zero).
    """
    as_of = _aware(as_of, "as_of")
    known = sorted((n for n in nominations if n.submitted_at <= as_of),
                   key=lambda n: (n.submitted_at, n.nomination_id))
    ids = [n.nomination_id for n in known]
    if len(set(ids)) != len(ids):
        raise ForwardValidationError("Nomination ids must be unique")
    by_period: dict[str, list[Nomination]] = {p: [] for p in periods}
    for nomination in known:
        by_period.setdefault(nomination.period, []).append(nomination)
    result = {}
    for period, items in by_period.items():
        deadline = terms.deadline(period)
        limits = terms.limits_for(period)
        outcomes, winner = [], None
        for nomination in items:
            reason = ""
            if terms.party is not None and nomination.party != terms.party:
                reason = f"only {terms.party} may nominate"
            elif nomination.submitted_at > deadline:
                reason = "submitted after the nomination deadline"
            elif limits is not None and limits.violation(nomination.quantity):
                reason = limits.violation(nomination.quantity)
            elif winner is not None and not terms.allow_revisions:
                reason = "revisions are not allowed"
            if reason:
                outcomes.append(NominationOutcome(nomination, False, reason))
            else:
                outcomes.append(NominationOutcome(nomination, True))
                winner = nomination
        result[period] = NominatedQuantity(period, winner.quantity if winner else None, winner, deadline,
                                           tuple(outcomes), as_of >= deadline)
    return result
