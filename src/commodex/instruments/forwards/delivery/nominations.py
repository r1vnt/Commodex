"""Quantity, timing and location nominations for future deliveries.

A nomination fixes some of an obligation's open characteristics: quantity
(within tolerance), a timing slot (inside the permitted window), a location
(the contract location or an approved substitute), a vessel or a terminal.
Statuses reuse the shared lifecycle :class:`NominationStatus`; nothing here
is a separate state machine. Every nomination and decision stays in the
history, and only records known at ``as_of`` are used.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ...lifecycle.nominations import NominationStatus
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from ..quantities.tolerances import ToleranceBand
from .windows import DeliveryWindow

__all__ = [
    "DeliveryNomination",
    "NominationDecision",
    "NominationRequirement",
    "NominationView",
    "resolve_delivery_nomination",
]

_FIELDS = ("quantity", "timing", "location", "vessel", "terminal")


def _aware(value, name):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True)
class NominationRequirement:
    """What must be nominated, by whom and by when.

    ``deadline`` is absolute; ``notice`` (alternatively) is a lead time before
    the obligation's window starts. ``fields`` lists the characteristics the
    nomination must state.
    """

    party: str
    fields: tuple[str, ...] = ("quantity",)
    deadline: datetime | None = None
    notice: timedelta | None = None
    allow_revisions: bool = True
    revision_deadline: datetime | None = None

    def __post_init__(self):
        object.__setattr__(self, "party", _text(self.party, "party"))
        unknown = set(self.fields) - set(_FIELDS)
        if unknown or not self.fields:
            raise ForwardValidationError(f"Nomination fields must be among {', '.join(_FIELDS)}")
        object.__setattr__(self, "fields", tuple(self.fields))
        if (self.deadline is None) == (self.notice is None):
            raise ForwardValidationError("Give either an absolute deadline or a notice period")
        if self.deadline is not None:
            _aware(self.deadline, "deadline")
        if self.notice is not None and self.notice < timedelta():
            raise ForwardValidationError("A notice period cannot be negative")
        if self.revision_deadline is not None:
            _aware(self.revision_deadline, "revision_deadline")

    def deadline_for(self, window: DeliveryWindow) -> datetime:
        return self.deadline if self.deadline is not None else window.start - self.notice

    def revisions_close(self, window: DeliveryWindow) -> datetime:
        return self.revision_deadline or self.deadline_for(window)


@dataclass(frozen=True, slots=True)
class DeliveryNomination:
    nomination_id: str
    obligation_id: str
    party: str
    submitted_at: datetime
    quantity: QuantityAmount | None = None
    timing: DeliveryWindow | None = None
    location: str | None = None
    vessel: str | None = None
    terminal: str | None = None
    supersedes: str | None = None

    def __post_init__(self):
        for name in ("nomination_id", "obligation_id", "party"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        _aware(self.submitted_at, "submitted_at")
        if self.quantity is not None and (not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude < 0):
            raise ForwardValidationError("A nominated quantity must be a non-negative QuantityAmount")
        if self.timing is not None and not isinstance(self.timing, DeliveryWindow):
            raise ForwardValidationError("A nominated timing must be a DeliveryWindow")

    def states(self, name: str) -> bool:
        return getattr(self, name) is not None


@dataclass(frozen=True, slots=True)
class NominationDecision:
    """The counterparty's or operator's response to a nomination."""

    nomination_id: str
    status: NominationStatus
    decided_at: datetime
    confirmed_quantity: QuantityAmount | None = None
    reason: str = ""

    def __post_init__(self):
        object.__setattr__(self, "nomination_id", _text(self.nomination_id, "nomination_id"))
        status = NominationStatus(self.status)
        if status not in (NominationStatus.CONFIRMED, NominationStatus.PARTIALLY_CONFIRMED, NominationStatus.REJECTED):
            raise ForwardValidationError("A decision confirms, partially confirms or rejects")
        object.__setattr__(self, "status", status)
        _aware(self.decided_at, "decided_at")
        if status is NominationStatus.PARTIALLY_CONFIRMED and self.confirmed_quantity is None:
            raise ForwardValidationError("A partial confirmation needs the confirmed quantity")


@dataclass(frozen=True, slots=True)
class NominationView:
    """The effective nomination of one obligation as known at ``as_of``."""

    deadline: datetime
    status: NominationStatus | None
    nomination: DeliveryNomination | None
    confirmed_quantity: QuantityAmount | None
    history: tuple[tuple[DeliveryNomination, str], ...] = field(default=())

    @property
    def rejected(self) -> tuple[tuple[DeliveryNomination, str], ...]:
        return tuple(item for item in self.history if item[1])


def _violation(nomination, requirement, window, band, locations, deadline, current):
    if nomination.party != requirement.party:
        return f"only {requirement.party} may nominate"
    if current is not None:
        if not requirement.allow_revisions:
            return "revisions are not allowed"
        if nomination.submitted_at > requirement.revisions_close(window):
            return "submitted after revisions closed"
    elif nomination.submitted_at > deadline:
        return "submitted after the nomination deadline"
    missing = [name for name in requirement.fields if not nomination.states(name)]
    if missing:
        return f"missing {', '.join(missing)}"
    if nomination.timing is not None and not window.covers(nomination.timing):
        return "nominated timing falls outside the permitted window"
    if nomination.location is not None and locations and nomination.location not in locations:
        return f"location {nomination.location} is not an eligible delivery location"
    if nomination.quantity is not None and band is not None and not band.contains(nomination.quantity):
        return "nominated quantity is outside the contractual tolerance"
    return ""


def resolve_delivery_nomination(requirement: NominationRequirement, nominations: Iterable[DeliveryNomination],
                                decisions: Iterable[NominationDecision] = (), *, window: DeliveryWindow,
                                as_of: datetime, band: ToleranceBand | None = None,
                                locations: Iterable[str] = ()) -> NominationView:
    """Apply nominations and decisions known at ``as_of`` to one obligation.

    The latest valid nomination is effective. Its status is ``SUBMITTED``
    until a decision on it is known (``CONFIRMED``, ``PARTIALLY_CONFIRMED`` or
    ``REJECTED``). A status of ``None`` means nothing valid was nominated.
    """
    as_of = _aware(as_of, "as_of")
    deadline = requirement.deadline_for(window)
    locations = tuple(locations)
    known = sorted((n for n in nominations if n.submitted_at <= as_of), key=lambda n: (n.submitted_at, n.nomination_id))
    current, history = None, []
    for nomination in known:
        reason = _violation(nomination, requirement, window, band, locations, deadline, current)
        history.append((nomination, reason))
        if not reason:
            current = nomination
    if current is None:
        return NominationView(deadline, None, None, None, tuple(history))
    decision = None
    for item in sorted(decisions, key=lambda d: d.decided_at):
        if item.nomination_id == current.nomination_id and item.decided_at <= as_of:
            decision = item
    if decision is None:
        return NominationView(deadline, NominationStatus.SUBMITTED, current, None, tuple(history))
    confirmed = None
    if decision.status is NominationStatus.CONFIRMED:
        confirmed = current.quantity
    elif decision.status is NominationStatus.PARTIALLY_CONFIRMED:
        confirmed = decision.confirmed_quantity
    return NominationView(deadline, decision.status, current, confirmed, tuple(history))
