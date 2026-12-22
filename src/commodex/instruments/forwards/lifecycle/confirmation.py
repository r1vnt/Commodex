"""Trade confirmation and delivery-schedule publication and confirmation.

A trade is confirmed when every party required to confirm has supplied a
matching confirmation of the same terms version. A confirmation of another
version is recorded but does not count. A delivery schedule likewise goes
from published to confirmed only on supplied confirmations.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ...lifecycle.enums import LifecycleEventStatus
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..references import PartyReference
from .definitions import ForwardEventType, forward_event

__all__ = [
    "ConfirmationRecord",
    "ConfirmationState",
    "ScheduleConfirmation",
    "confirmation_state",
    "schedule_events",
]


def _aware(value, name):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ForwardValidationError(f"{name} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class ConfirmationRecord:
    """One party's confirmation of a stated terms version, by a stated method (platform, SWIFT, signed paper)."""

    confirmation_id: str
    trade_id: str
    party: PartyReference
    terms_version: str
    confirmed_at: datetime
    method: str
    reference: str | None = None

    def __post_init__(self):
        for name in ("confirmation_id", "trade_id", "terms_version", "method"):
            object.__setattr__(self, name, _text(str(getattr(self, name)), name))
        if not isinstance(self.party, PartyReference):
            raise ForwardValidationError("A confirmation names its party")
        _aware(self.confirmed_at, "confirmed_at")


@dataclass(frozen=True, slots=True)
class ConfirmationState:
    confirmed: bool
    confirmed_by: tuple[PartyReference, ...]
    awaiting: tuple[PartyReference, ...]
    mismatched: tuple[ConfirmationRecord, ...]
    confirmed_at: datetime | None = None

    def event(self, *, instrument_id: str, trade_id: str, terms_version: str):
        """The confirmation event once every party has confirmed; ``None`` before that."""
        if not self.confirmed:
            return None
        return forward_event(ForwardEventType.CONFIRMATION, event_id=f"{instrument_id}:confirmation",
                             instrument_id=instrument_id, occurred_at=self.confirmed_at,
                             payload={"trade_id": trade_id, "terms_version": terms_version,
                                      "parties": ",".join(p.party_id for p in self.confirmed_by)})


def confirmation_state(records, *, trade_id: str, terms_version: str, parties, as_of: datetime) -> ConfirmationState:
    """Which of ``parties`` have confirmed ``terms_version`` of ``trade_id`` by ``as_of``."""
    _aware(as_of, "as_of")
    parties = tuple(parties)
    known = [r for r in records if r.trade_id == trade_id and r.confirmed_at <= as_of]
    matching = {r.party: r for r in sorted(known, key=lambda r: r.confirmed_at) if r.terms_version == terms_version}
    mismatched = tuple(r for r in known if r.terms_version != terms_version)
    confirmed_by = tuple(p for p in parties if p in matching)
    awaiting = tuple(p for p in parties if p not in matching)
    done = not awaiting and bool(parties)
    when = max(matching[p].confirmed_at for p in confirmed_by) if done else None
    return ConfirmationState(done, confirmed_by, awaiting, mismatched, when)


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduleConfirmation:
    schedule_id: str
    party: PartyReference
    confirmed_at: datetime

    def __post_init__(self):
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        _aware(self.confirmed_at, "confirmed_at")


def schedule_events(*, instrument_id: str, schedule_id: str, published_at: datetime, confirmations=(),
                    required=()):
    """Publication, and confirmation once every required party has confirmed this schedule."""
    _aware(published_at, "published_at")
    events = [forward_event(ForwardEventType.SCHEDULE_PUBLICATION, event_id=f"{schedule_id}:published",
                            instrument_id=instrument_id, occurred_at=published_at,
                            payload={"schedule_id": schedule_id})]
    mine = {c.party: c for c in confirmations if c.schedule_id == schedule_id and c.confirmed_at >= published_at}
    required = tuple(required)
    if required and all(p in mine for p in required):
        events.append(forward_event(
            ForwardEventType.SCHEDULE_CONFIRMATION, event_id=f"{schedule_id}:confirmed", instrument_id=instrument_id,
            status=LifecycleEventStatus.CONFIRMED, occurred_at=max(mine[p].confirmed_at for p in required),
            dependencies=(f"{schedule_id}:published",), payload={"schedule_id": schedule_id},
        ))
    return tuple(events)
