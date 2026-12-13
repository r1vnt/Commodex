"""Immutable proposals, outstanding obligation links and version history."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.settlement.types import CashObligation, PhysicalObligation
from ...specifications.identifiers import _text
from ..events.corrections import EventCorrectionResult
from ..types import (
    LifecycleEventId, LifecycleRevision, LifecycleSchedule, TemporalPoint,
    _freeze_mapping, _temporal_point, _utc_instant,
)


class AmendmentKind(StrEnum):
    DISRUPTION = "disruption"
    EXPIRY_CHANGE = "expiry_change"
    DELIVERY_CHANGE = "delivery_change"
    HOLIDAY_AMENDMENT = "holiday_amendment"
    BENCHMARK_CHANGE = "benchmark_change"
    QUANTITY_CHANGE = "quantity_change"
    CONTRACT_EXTENSION = "contract_extension"
    PAYMENT_EXTENSION = "payment_extension"
    NOVATION = "novation"
    PRODUCT_REPLACEMENT = "product_replacement"
    CORRECTION = "correction"
    PARTIAL_TERMINATION = "partial_termination"


def _ids(values):
    if isinstance(values, (str, bytes)):
        raise TypeError("Expected a collection of event IDs")
    result = tuple(LifecycleEventId(v) for v in values)
    if len(set(result)) != len(result):
        raise ValueError("Duplicate event ID")
    return result


@dataclass(frozen=True, slots=True)
class ObligationLink:
    """An outstanding obligation and its contractual drivers in this version."""

    obligation: CashObligation | PhysicalObligation
    event_ids: tuple[LifecycleEventId, ...]
    due_event_id: LifecycleEventId | None = None

    def __post_init__(self):
        if not isinstance(self.obligation, (CashObligation, PhysicalObligation)):
            raise TypeError("Expected a Core cash or physical obligation")
        ids = _ids(self.event_ids)
        if not ids:
            raise ValueError("An obligation requires a driving event")
        object.__setattr__(self, "event_ids", ids)
        if self.due_event_id is not None:
            due = LifecycleEventId(self.due_event_id)
            if due not in ids:
                raise ValueError("Due event must be one of the obligation's drivers")
            object.__setattr__(self, "due_event_id", due)


@dataclass(frozen=True, slots=True, kw_only=True)
class Amendment:
    amendment_id: str
    kind: AmendmentKind
    reason: str
    event_ids: tuple[LifecycleEventId, ...]
    new_dates: Mapping[str, TemporalPoint] = field(default_factory=dict)
    changes: Mapping[str, object] = field(default_factory=dict)
    expected_version: str | None = None
    effective_at: TemporalPoint | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", AmendmentKind(self.kind))
        object.__setattr__(self, "event_ids", _ids(self.event_ids))
        if not self.event_ids:
            raise ValueError("An amendment needs at least one target event")
        for key in ("reason", "amendment_id", "expected_version"):
            if key != "expected_version" or self.expected_version is not None:
                object.__setattr__(self, key, _text(getattr(self, key), key))
        dates = {LifecycleEventId(k): _temporal_point(v, "new date") for k, v in self.new_dates.items()}
        if None in dates.values():
            raise ValueError("Replacement dates cannot be empty")
        object.__setattr__(self, "new_dates", MappingProxyType(dates))
        object.__setattr__(self, "changes", _freeze_mapping(self.changes))
        object.__setattr__(self, "effective_at", _temporal_point(self.effective_at, "effective_at"))
        for key in ("published_at", "recorded_at"):
            object.__setattr__(self, key, _utc_instant(getattr(self, key), key))


@dataclass(frozen=True, slots=True)
class LifecycleVersion:
    schedule: LifecycleSchedule
    obligations: tuple[ObligationLink, ...] = ()
    revision: LifecycleRevision | None = None
    previous: LifecycleVersion | None = field(default=None, repr=False)

    def __post_init__(self):
        if not isinstance(self.schedule, LifecycleSchedule):
            raise TypeError("Expected LifecycleSchedule")
        events = {event.event_id for event in self.schedule.events}
        links = tuple(self.obligations)
        seen = set()
        for link in links:
            if not isinstance(link, ObligationLink):
                raise TypeError("Expected ObligationLink")
            if link.obligation.obligation_id in seen:
                raise ValueError("Duplicate obligation")
            seen.add(link.obligation.obligation_id)
            if not events.issuperset(link.event_ids):
                raise ValueError("Unknown obligation driver")
        object.__setattr__(self, "obligations", links)
        if self.revision is not None:
            if (self.revision.instrument_id, self.revision.lifecycle_id) != (
                self.schedule.instrument_id, self.schedule.lifecycle_id
            ):
                raise ValueError("Revision belongs to another lifecycle")
        if self.previous is not None and (
            self.revision is None or self.revision.supersedes_revision_id != self.previous.version
        ):
            raise ValueError("Broken revision chain")

    @property
    def version(self):
        return self.revision.revision_id if self.revision else self.schedule.schedule_id


def as_version(value):
    return value if isinstance(value, LifecycleVersion) else LifecycleVersion(value)


@dataclass(frozen=True, slots=True)
class AmendmentImpact:
    affected_event_ids: tuple[LifecycleEventId, ...]
    affected_obligation_ids: tuple[str, ...]
    requires_dates: tuple[LifecycleEventId, ...]


@dataclass(frozen=True, slots=True)
class AmendmentResult:
    original_version: LifecycleVersion
    amended_version: LifecycleVersion
    impact: AmendmentImpact
    corrections: tuple[EventCorrectionResult, ...]

    @property
    def original_schedule(self):
        return self.original_version.schedule

    @property
    def amended_schedule(self):
        return self.amended_version.schedule

    @property
    def revision(self):
        return self.amended_version.revision
