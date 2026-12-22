"""Forward cargo delivery: delivery month, loading, arrival and laycan windows, vessels and destinations.

:class:`CargoTerms` holds what the contract fixes for one future cargo.
Later facts (laycan narrowing, vessel and terminal nominations, destination
elections, schedule revisions) are separate dated records checked against
those terms, so the original terms stay readable. Freight and cargo
economics are not modelled here: ``linked_obligations`` references the
freight obligations or instruments that carry them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum

from ....core.conventions.delivery import PhysicalDeliveryMechanism
from ....core.conventions.quantity.tolerances import QuantityToleranceRule
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from ..quantities.tolerances import ToleranceBand, tolerance_band
from .physical import ForwardDeliveryObligation
from .windows import DeliveryWindow, WindowKind

__all__ = [
    "CargoNomination",
    "CargoSchedule",
    "CargoTerms",
    "DestinationElection",
    "DestinationRestriction",
    "DestinationRight",
    "NoticeAnchor",
    "NoticeRequirement",
    "cargo_obligation",
    "check_destination",
    "check_notice",
    "elect_destination",
    "notice_deadline",
    "resolve_cargo_nominations",
]


def _aware(value, name):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True)
class DestinationRestriction:
    """Permitted and prohibited destinations; ``allowed=None`` means any destination not prohibited."""

    allowed: frozenset[str] | None = None
    prohibited: frozenset[str] = frozenset()

    def __post_init__(self):
        if self.allowed is not None:
            object.__setattr__(self, "allowed", frozenset(self.allowed))
        object.__setattr__(self, "prohibited", frozenset(self.prohibited))
        if self.allowed is not None and self.allowed & self.prohibited:
            raise ForwardValidationError("A destination cannot be both allowed and prohibited")

    def violation(self, destination: str) -> str | None:
        if destination in self.prohibited:
            return f"{destination} is a prohibited destination"
        if self.allowed is not None and destination not in self.allowed:
            return f"{destination} is not a permitted destination"
        return None


@dataclass(frozen=True, slots=True)
class DestinationRight:
    """A party's right to divert the cargo to one of ``options`` with notice."""

    holder: str
    options: frozenset[str]
    notice: timedelta = timedelta()
    deadline: datetime | None = None

    def __post_init__(self):
        object.__setattr__(self, "holder", _text(self.holder, "holder"))
        object.__setattr__(self, "options", frozenset(self.options))
        if not self.options:
            raise ForwardValidationError("A destination right needs at least one alternative destination")
        if self.deadline is not None:
            _aware(self.deadline, "deadline")


class NoticeAnchor(StrEnum):
    LOADING_WINDOW_START = "loading_window_start"
    LAYCAN_START = "laycan_start"
    ARRIVAL_WINDOW_START = "arrival_window_start"


@dataclass(frozen=True, slots=True)
class NoticeRequirement:
    """A notice that ``from_party`` must give ``lead_time`` before an anchor (e.g. ETA notices)."""

    notice_id: str
    from_party: str
    lead_time: timedelta
    anchor: NoticeAnchor = NoticeAnchor.LOADING_WINDOW_START
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "notice_id", _text(self.notice_id, "notice_id"))
        object.__setattr__(self, "from_party", _text(self.from_party, "from_party"))
        object.__setattr__(self, "anchor", NoticeAnchor(self.anchor))
        if self.lead_time < timedelta():
            raise ForwardValidationError("A notice lead time cannot be negative")


@dataclass(frozen=True, slots=True)
class CargoTerms:
    cargo_id: str
    instrument_id: str
    delivery_month: DeliveryWindow
    loading_window: DeliveryWindow
    expected_quantity: QuantityAmount
    load_location: str
    arrival_window: DeliveryWindow | None = None
    laycan: DeliveryWindow | None = None
    tolerance: QuantityToleranceRule | None = None
    destinations: DestinationRestriction = field(default_factory=DestinationRestriction)
    destination_rights: tuple[DestinationRight, ...] = ()
    notices: tuple[NoticeRequirement, ...] = ()
    vessel_nominator: str | None = None
    partial_permitted: bool = False
    linked_obligations: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "cargo_id", _text(self.cargo_id, "cargo_id"))
        object.__setattr__(self, "instrument_id", _text(self.instrument_id, "instrument_id"))
        object.__setattr__(self, "load_location", _text(self.load_location, "load_location"))
        if not isinstance(self.expected_quantity, QuantityAmount) or self.expected_quantity.magnitude <= 0:
            raise ForwardValidationError("A cargo needs a positive expected quantity")
        tolerance_band(self.expected_quantity, self.tolerance)
        if self.loading_window.kind not in (WindowKind.LOADING, WindowKind.DELIVERY):
            raise ForwardValidationError("The loading window must be a loading window")
        if not self.delivery_month.overlaps(self.loading_window):
            raise ForwardValidationError("The loading window must fall in the agreed delivery month")
        if self.laycan is not None and not self.loading_window.covers(self.laycan):
            raise ForwardValidationError("The laycan must lie inside the loading window")
        if self.arrival_window is not None and self.arrival_window.start < self.loading_window.start:
            raise ForwardValidationError("The arrival window cannot start before loading")
        object.__setattr__(self, "destination_rights", tuple(self.destination_rights))
        object.__setattr__(self, "notices", tuple(self.notices))
        object.__setattr__(self, "linked_obligations", tuple(_text(r, "linked obligation") for r in self.linked_obligations))

    @property
    def band(self) -> ToleranceBand:
        return tolerance_band(self.expected_quantity, self.tolerance)

    @property
    def effective_window(self) -> DeliveryWindow:
        """The narrowest agreed loading window: the laycan if set, otherwise the loading window."""
        return self.laycan or self.loading_window

    def with_laycan(self, start: datetime, end: datetime) -> CargoTerms:
        """Narrow the loading window to a laycan (returns new terms; the original stays intact)."""
        laycan = self.loading_window.narrowed(f"{self.cargo_id}-LAYCAN", start, end, kind=WindowKind.LAYCAN)
        return replace(self, laycan=laycan)


def notice_deadline(terms: CargoTerms, requirement: NoticeRequirement) -> datetime:
    anchors = {
        NoticeAnchor.LOADING_WINDOW_START: terms.loading_window.start,
        NoticeAnchor.LAYCAN_START: terms.laycan.start if terms.laycan else None,
        NoticeAnchor.ARRIVAL_WINDOW_START: terms.arrival_window.start if terms.arrival_window else None,
    }
    anchor = anchors[requirement.anchor]
    if anchor is None:
        raise ForwardValidationError(f"Notice {requirement.notice_id} is anchored to a window the cargo does not have")
    return anchor - requirement.lead_time


def check_notice(terms: CargoTerms, notice_id: str, *, given_at: datetime, party: str) -> None:
    """Raise unless the notice was given by the right party in time."""
    requirement = next((n for n in terms.notices if n.notice_id == notice_id), None)
    if requirement is None:
        raise ForwardValidationError(f"No notice requirement {notice_id!r}")
    if party != requirement.from_party:
        raise ForwardValidationError(f"Notice {notice_id} must come from {requirement.from_party}")
    if _aware(given_at, "given_at") > notice_deadline(terms, requirement):
        raise ForwardValidationError(f"Notice {notice_id} was given after its deadline")


def check_destination(terms: CargoTerms, destination: str) -> None:
    reason = terms.destinations.violation(_text(destination, "destination"))
    if reason:
        raise ForwardValidationError(reason)


@dataclass(frozen=True, slots=True)
class DestinationElection:
    cargo_id: str
    party: str
    destination: str
    elected_at: datetime


def elect_destination(terms: CargoTerms, *, party: str, destination: str, elected_at: datetime) -> DestinationElection:
    """Exercise an alternative destination right, checked against restrictions, holder and notice."""
    _aware(elected_at, "elected_at")
    check_destination(terms, destination)
    for right in terms.destination_rights:
        if right.holder != party or destination not in right.options:
            continue
        deadline = right.deadline or (terms.effective_window.start - right.notice)
        if elected_at > deadline:
            raise ForwardValidationError("The destination election was made after its deadline")
        return DestinationElection(terms.cargo_id, party, destination, elected_at)
    raise ForwardValidationError(f"{party} holds no right to divert {terms.cargo_id} to {destination}")


@dataclass(frozen=True, slots=True)
class CargoNomination:
    """A nominated vessel and/or terminal for a cargo; later nominations replace earlier ones."""

    cargo_id: str
    party: str
    nominated_at: datetime
    vessel: str | None = None
    terminal: str | None = None

    def __post_init__(self):
        _aware(self.nominated_at, "nominated_at")
        if self.vessel is None and self.terminal is None:
            raise ForwardValidationError("Nominate a vessel, a terminal or both")


def resolve_cargo_nominations(terms: CargoTerms, nominations: Iterable[CargoNomination], *,
                              as_of: datetime) -> dict[str, str | None]:
    """The vessel and terminal in effect at ``as_of``; nominations after the window opens are refused."""
    vessel = terminal = None
    for nomination in sorted(nominations, key=lambda n: n.nominated_at):
        if nomination.cargo_id != terms.cargo_id or nomination.nominated_at > as_of:
            continue
        if terms.vessel_nominator is not None and nomination.party != terms.vessel_nominator:
            raise ForwardValidationError(f"Only {terms.vessel_nominator} may nominate for {terms.cargo_id}")
        if nomination.nominated_at >= terms.effective_window.start:
            raise ForwardValidationError("Nominations must be made before the loading window opens")
        vessel = nomination.vessel or vessel
        terminal = nomination.terminal or terminal
    return {"vessel": vessel, "terminal": terminal}


def cargo_obligation(terms: CargoTerms, **obligation_terms) -> ForwardDeliveryObligation:
    """The generic delivery obligation for one cargo (vessel loading at the load location)."""
    return ForwardDeliveryObligation(
        terms.cargo_id, terms.instrument_id, terms.expected_quantity, terms.effective_window, terms.load_location,
        mechanism=obligation_terms.pop("mechanism", PhysicalDeliveryMechanism.VESSEL_LOADING),
        tolerance=terms.tolerance, partial_permitted=terms.partial_permitted,
        linked_obligations=terms.linked_obligations, **obligation_terms)


@dataclass(frozen=True, slots=True)
class CargoSchedule:
    """A cargo programme with its revisions; every revision stays readable."""

    programme_id: str
    revisions: tuple[tuple[datetime, str, tuple[CargoTerms, ...]], ...]

    @classmethod
    def original(cls, programme_id: str, cargoes: Iterable[CargoTerms], *, agreed_at: datetime) -> CargoSchedule:
        return cls(programme_id, ((_aware(agreed_at, "agreed_at"), "original programme", tuple(cargoes)),))

    @property
    def current(self) -> tuple[CargoTerms, ...]:
        return self.revisions[-1][2]

    def as_of(self, at: datetime) -> tuple[CargoTerms, ...]:
        in_force = [cargoes for when, _, cargoes in self.revisions if when <= at]
        if not in_force:
            raise ForwardValidationError("No cargo programme was in force at that time")
        return in_force[-1]

    def revise(self, cargoes: Iterable[CargoTerms], *, revised_at: datetime, reason: str) -> CargoSchedule:
        if _aware(revised_at, "revised_at") < self.revisions[-1][0]:
            raise ForwardValidationError("Revisions must be in time order")
        cargoes = tuple(cargoes)
        if len({c.cargo_id for c in cargoes}) != len(cargoes):
            raise ForwardValidationError("Cargo ids must be unique")
        return replace(self, revisions=(*self.revisions, (revised_at, _text(reason, "reason"), cargoes)))
