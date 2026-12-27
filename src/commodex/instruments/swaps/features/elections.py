"""Elections under a swap's features: who may elect, what, and by when.

A feature records the contractual right; an election is a party's supplied
decision under it. This module decides whether an election is valid. It
never chooses for a party: the optimal decision is valuation, which belongs
to Options.

Rules by feature kind:

============== ======================== =========================================
Kind           Decisions                Deadline
============== ======================== =========================================
extendible     ``extend``, ``decline``  ``notice_deadline``, else ``notice_days``
                                        calendar days before ``extension_date``
cancellable    ``cancel``, ``decline``  ``notice_days`` before the chosen
               (with ``exercise_date``) ``exercise_date`` (one of
                                        ``exercise_dates``), or ``notice_deadline``
volume_rights  ``quantity`` (with a     ``notice_deadline`` when stated
               ``quantity`` detail)
bounded,       none: applied            —
participation  automatically
============== ======================== =========================================

A deadline is an exact moment (:class:`NoticeDeadline`). A timestamp is used
as given. A date is read in the feature's ``notice_timezone`` (an IANA
name, e.g. ``Europe/London``): by ``notice_time`` (``HH:MM``) on that day
when stated, otherwise by the end of that day. With no ``notice_timezone``
the date is read in UTC, and the deadline says so (``zone_stated`` is false)
so validation can report the assumption. Two valid elections under one
feature with different decisions conflict, and neither is applied. A right
with no election by its deadline lapses: its default (``DEFAULTS``) applies.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ...base.parties import PartyRole
from ..enums import FeatureKind
from ..exceptions import InvalidSwapFeatureError
from ..terms import SwapFeature

__all__ = ["DECISIONS", "DEFAULTS", "ElectionOutcome", "FeatureElection", "NoticeDeadline", "check_election",
           "election_deadline", "notice_deadline", "review_elections"]

DECISIONS: Mapping[FeatureKind, frozenset[str]] = MappingProxyType({
    FeatureKind.EXTENDIBLE: frozenset({"extend", "decline"}),
    FeatureKind.CANCELLABLE: frozenset({"cancel", "decline"}),
    FeatureKind.VOLUME_RIGHTS: frozenset({"quantity"}),
})

DEFAULTS: Mapping[FeatureKind, str] = MappingProxyType({
    FeatureKind.EXTENDIBLE: "no extension: the swap ends on its termination date",
    FeatureKind.CANCELLABLE: "no cancellation: the swap continues",
    FeatureKind.VOLUME_RIGHTS: "no change: the contracted quantity applies",
})


@dataclass(frozen=True, slots=True, kw_only=True)
class FeatureElection:
    """A party's election under one of the swap's features."""

    feature_id: str
    decided_by: PartyRole
    made_at: datetime
    decision: str  # e.g. "exercise", "extend", "cancel", or a volume or price choice
    details: Mapping[str, str] = field(default_factory=dict)
    amendment_id: str | None = None  # the version the election produced, if it changed the terms

    def __post_init__(self):
        object.__setattr__(self, "decided_by", PartyRole(self.decided_by))
        object.__setattr__(self, "details", MappingProxyType(dict(self.details)))


def _day(value) -> date | datetime | None:
    if value is None or isinstance(value, (date, datetime)):
        return value
    text = str(value)
    return datetime.fromisoformat(text) if "T" in text else date.fromisoformat(text)


def election_deadline(feature: SwapFeature, election: FeatureElection | None = None) -> date | datetime | None:
    """The last day (or moment) an election under ``feature`` can be made; None when the terms state none."""
    terms = feature.terms
    stated = _day(terms.get("notice_deadline"))
    if stated is not None:
        return stated
    days = terms.get("notice_days")
    if days is None:
        return None
    if feature.kind is FeatureKind.EXTENDIBLE:
        anchor = _day(terms.get("extension_date"))
    elif feature.kind is FeatureKind.CANCELLABLE:
        chosen = election.details.get("exercise_date") if election is not None else None
        dates = sorted(_day(d) for d in terms.get("exercise_dates") or ())
        anchor = _day(chosen) if chosen is not None else (dates[-1] if dates else None)
    else:
        anchor = None
    if anchor is None:
        return None
    anchor = anchor.date() if isinstance(anchor, datetime) else anchor
    return anchor - timedelta(days=int(days))


@dataclass(frozen=True, slots=True, kw_only=True)
class NoticeDeadline:
    """The exact moment by which an election must be made.

    ``moment`` is the last valid instant when ``inclusive``; otherwise it is the
    first instant after the deadline (the start of the next day, for a
    deadline that runs to the end of a day). ``zone_stated`` is false when the
    terms named no time zone and UTC was assumed.
    """

    moment: datetime
    inclusive: bool
    timezone: str
    zone_stated: bool
    day: date | None = None  # the stated or derived deadline day, when the terms give a date
    time_stated: bool = False

    def missed_by(self, moment: datetime) -> bool:
        """True when an election made at ``moment`` (or a cutoff at it) is after the deadline."""
        return moment > self.moment if self.inclusive else moment >= self.moment

    def describe(self) -> str:
        if self.day is None:
            return self.moment.isoformat()
        if self.time_stated:
            return f"{self.day.isoformat()} {self.moment.strftime('%H:%M')} {self.timezone}"
        assumed = "" if self.zone_stated else ", assumed: no notice time zone stated"
        return f"{self.day.isoformat()} (end of day, {self.timezone}{assumed})"


def notice_deadline(feature: SwapFeature, election: FeatureElection | None = None) -> NoticeDeadline | None:
    """The exact deadline for an election under ``feature``; None when the terms state none."""
    stated = election_deadline(feature, election)
    if stated is None:
        return None
    if isinstance(stated, datetime):
        if stated.tzinfo is None:
            raise InvalidSwapFeatureError(f"{feature.feature_id}: a notice deadline timestamp states its UTC offset")
        return NoticeDeadline(moment=stated, inclusive=True, timezone=str(stated.tzinfo), zone_stated=True,
                              time_stated=True)
    terms = feature.terms
    zone_name = terms.get("notice_timezone")
    try:
        zone = ZoneInfo(str(zone_name)) if zone_name else UTC
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise InvalidSwapFeatureError(f"{feature.feature_id}: unknown notice time zone {zone_name!r}") from exc
    label = str(zone_name) if zone_name else "UTC"
    cutoff = terms.get("notice_time")
    if cutoff is not None:
        try:
            at = cutoff if isinstance(cutoff, time) else time.fromisoformat(str(cutoff))
        except ValueError as exc:
            raise InvalidSwapFeatureError(f"{feature.feature_id}: notice_time is HH:MM, not {cutoff!r}") from exc
        return NoticeDeadline(moment=datetime.combine(stated, at, zone), inclusive=True, timezone=label,
                              zone_stated=bool(zone_name), day=stated, time_stated=True)
    return NoticeDeadline(moment=datetime.combine(stated + timedelta(days=1), time(0), zone), inclusive=False,
                          timezone=label, zone_stated=bool(zone_name), day=stated)


def check_election(feature: SwapFeature, election: FeatureElection) -> str | None:
    """Why ``election`` is not valid under ``feature``; None when it is."""
    if str(election.feature_id) != str(feature.feature_id):
        return f"names feature {election.feature_id}, not {feature.feature_id}"
    if not feature.needs_election or feature.kind not in DECISIONS:
        return f"{feature.feature_id} ({feature.kind.value}) applies automatically and takes no election"
    if election.decided_by != feature.holder:
        return f"{election.decided_by.value} cannot elect under {feature.feature_id}; {feature.holder.value} holds it"
    if election.decision not in DECISIONS[feature.kind]:
        return f"{election.decision!r} is not a decision under a {feature.kind.value} feature " \
               f"({', '.join(sorted(DECISIONS[feature.kind]))})"
    if feature.kind is FeatureKind.CANCELLABLE and election.decision == "cancel":
        chosen = election.details.get("exercise_date")
        allowed = {_day(d) for d in feature.terms.get("exercise_dates") or ()}
        if chosen is None or _day(chosen) not in allowed:
            return f"cancels on {chosen}, which is not one of the exercise dates"
    if feature.kind is FeatureKind.VOLUME_RIGHTS:
        try:
            quantity = Decimal(str(election.details.get("quantity")))
        except (InvalidOperation, ValueError):
            return "a volume election states a quantity"
        low, high = feature.terms.get("minimum"), feature.terms.get("maximum")
        if low is not None and quantity < Decimal(str(low)) or high is not None and quantity > Decimal(str(high)):
            return f"elects {quantity}, outside the permitted {low}–{high}"
    deadline = notice_deadline(feature, election)
    if deadline is not None and deadline.missed_by(election.made_at):
        return f"made {election.made_at.isoformat()}, after the deadline {deadline.describe()}"
    return None


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectionOutcome:
    """Every supplied election sorted, and each right's position at the cutoff."""

    accepted: tuple[FeatureElection, ...]
    refused: tuple[tuple[FeatureElection, str], ...]  # (election, reason)
    conflicting: tuple[tuple[str, tuple[FeatureElection, ...]], ...]  # (feature id, elections that disagree)
    outstanding: tuple[SwapFeature, ...]  # needs an election, none yet, deadline not passed
    lapsed: tuple[SwapFeature, ...]  # needed an election, none by the deadline: the default applies


def review_elections(features: Iterable[SwapFeature], elections: Iterable[FeatureElection], *,
                     known_at: datetime) -> ElectionOutcome:
    """Sort the elections known at ``known_at`` under ``features``."""
    features = {str(f.feature_id): f for f in features}
    valid: dict[str, list[FeatureElection]] = {}
    refused: list[tuple[FeatureElection, str]] = []
    for election in sorted(elections, key=lambda e: e.made_at):
        if election.made_at > known_at:
            continue
        feature = features.get(str(election.feature_id))
        reason = f"names feature {election.feature_id}, which the swap does not have" if feature is None \
            else check_election(feature, election)
        if reason is None:
            valid.setdefault(str(election.feature_id), []).append(election)
        else:
            refused.append((election, reason))
    accepted, conflicting = [], []
    for feature_id, found in valid.items():
        if len({(e.decision, tuple(sorted(e.details.items()))) for e in found}) > 1:
            conflicting.append((feature_id, tuple(found)))
        else:
            accepted.append(found[-1])
    decided = {str(e.feature_id) for e in accepted} | {f for f, _ in conflicting}
    outstanding, lapsed = [], []
    for feature in features.values():
        if not feature.needs_election or feature.kind not in DECISIONS or str(feature.feature_id) in decided:
            continue
        deadline = notice_deadline(feature)
        (lapsed if deadline is not None and deadline.missed_by(known_at) else outstanding).append(feature)
    return ElectionOutcome(accepted=tuple(accepted), refused=tuple(refused), conflicting=tuple(conflicting),
                           outstanding=tuple(outstanding), lapsed=tuple(lapsed))
