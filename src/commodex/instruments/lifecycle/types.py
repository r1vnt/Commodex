"""Shared immutable types for Commodex instrument lifecycles (Section 3.1).

Reconciles instrument-level lifecycle records with Core Calendar lifecycle
primitives (:mod:`commodex.core.calendar.lifecycle.types`), Core Conventions
provenance/effective-period types, and Instrument Specification identifiers.

Design invariants:
- Six distinct timestamps are modelled separately on events and revisions:
  ``scheduled_at``, ``effective_at``, ``occurred_at``, ``published_at``,
  ``recorded_at``, and ``processed_at``. They are never conflated.
- Date-only events retain exact ``datetime.date`` precision and are never
  assigned an invented midnight timestamp.
- Timestamp instants require timezone-aware ``datetime`` or Core
  :class:`~commodex.core.calendar.types.UTCTimestamp`; naive ``datetime`` values
  are rejected.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import Enum
from types import MappingProxyType
from typing import Any, Self, TypeAlias
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .enums import (
    AmendmentPolicy,
    BoundaryPolicy,
    CalendarLifecycleState,
    ContractEventType,
    CutoffType,
    EventRelationship,
    EventResolutionStatus,
    LifecycleCompleteness,
    LifecycleEventStatus,
    LifecycleEventType,
    LifecycleTriggerType,
    LifecycleWindowType,
    TemporalPrecision,
)
from ...core.calendar.lifecycle.types import content_hash as _lifecycle_hash
from ...core.calendar.lifecycle.types import temporal as _core_temporal
from ...core.calendar.provenance import freeze_audit_value
from ...core.calendar.types import CalendarProvenance, DateRange, DeliveryPeriod, UTCTimestamp, YearMonth
from ...core.conventions.types import ConventionSource, EffectivePeriod
from ..specifications.identifiers import (
    CommodityId,
    ContractId,
    InstrumentId,
    ProductId,
    SpecificationVersion,
    _Identifier,
    _text,
)
from ..specifications.types import SpecificationReference

__all__ = (
    "TemporalPoint",
    "LifecycleId",
    "LifecycleEventId",
    "LifecycleMetadata",
    "LifecycleCondition",
    "LifecycleDependency",
    "LifecycleWindow",
    "LifecycleDeadline",
    "LifecycleTrigger",
    "LifecycleRule",
    "LifecycleEvent",
    "LifecycleSchedule",
    "LifecycleContext",
    "LifecycleState",
    "LifecycleTransition",
    "LifecycleResult",
    "LifecycleRevision",
    "LifecycleSnapshot",
    "LifecycleReference",
)

TemporalPoint: TypeAlias = date | UTCTimestamp


# ---------------------------------------------------------------------------
# Internal validation & normalisation helpers
# ---------------------------------------------------------------------------


def _opt_text(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, Enum):
        value = value.value
    return _text(str(value), name)


def _label(value: Any, name: str) -> str:
    if isinstance(value, Enum):
        return _text(str(value.value), name)
    return _text(value, name)


def _validate_timezone(tz: str | None) -> str | None:
    if tz is None:
        return None
    cleaned = _text(tz, "timezone")
    if cleaned.upper() == "UTC":
        return "UTC"
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Unknown or invalid IANA timezone: {tz!r}") from exc
    return cleaned


def _temporal_point(value: Any, name: str) -> TemporalPoint | None:
    """Preserve civil ``date`` precision without inventing midnight; convert aware ``datetime`` to ``UTCTimestamp``."""
    if value is None:
        return None
    if type(value) is date:
        return value
    if isinstance(value, UTCTimestamp):
        return value
    if type(value) is datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(
                f"{name} datetime must be timezone-aware (use exact datetime.date for date-only events)"
            )
        return _core_temporal(value)
    raise TypeError(f"{name} must be a date, timezone-aware datetime, UTCTimestamp, or None; got {type(value).__name__}")


def _utc_instant(value: Any, name: str) -> UTCTimestamp | None:
    """Require an absolute UTC instant (no date-only fallback)."""
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value
    if type(value) is datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be a timezone-aware datetime")
        return UTCTimestamp(value)
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp; got {type(value).__name__}")


def _freeze_mapping(data: Mapping[str, object] | None, name: str = "parameters") -> Mapping[str, object]:
    if data is None:
        return MappingProxyType({})
    if not isinstance(data, Mapping):
        raise TypeError(f"{name} must be a mapping")
    return freeze_audit_value(data)


def _is_date_only_point(point: TemporalPoint | None) -> bool:
    return type(point) is date


def _compare_same_precision(left: TemporalPoint, right: TemporalPoint, *, label: str) -> int:
    """Compare two temporal points strictly within the same precision domain (never inventing midnight)."""
    left_is_date = type(left) is date
    right_is_date = type(right) is date
    if left_is_date != right_is_date:
        raise TypeError(
            f"Cannot implicitly compare date-only and timestamp values for {label}; "
            "convert explicitly with a timezone/cutoff rule."
        )
    if left < right:
        return -1
    if left > right:
        return 1
    return 0


def _coerce_event_type(value: Any, name: str = "event_type") -> LifecycleEventType | ContractEventType | str:
    if isinstance(value, (LifecycleEventType, ContractEventType)):
        return value
    if isinstance(value, Enum):
        value = str(value.value)
    cleaned = _text(value, name)
    for enum_cls in (LifecycleEventType, ContractEventType):
        try:
            return enum_cls(cleaned)
        except ValueError:
            continue
    return cleaned


def _coerce_event_status(value: Any, name: str = "status") -> LifecycleEventStatus | EventResolutionStatus | str:
    if isinstance(value, (LifecycleEventStatus, EventResolutionStatus)):
        return value
    if isinstance(value, Enum):
        value = str(value.value)
    cleaned = _text(value, name)
    for enum_cls in (LifecycleEventStatus, EventResolutionStatus):
        try:
            return enum_cls(cleaned)
        except ValueError:
            continue
    return cleaned


def _coerce_trigger_type(value: Any, name: str = "trigger_kind") -> LifecycleTriggerType | str:
    if isinstance(value, LifecycleTriggerType):
        return value
    if isinstance(value, Enum):
        value = str(value.value)
    cleaned = _text(value, name)
    try:
        return LifecycleTriggerType(cleaned)
    except ValueError:
        return cleaned


def _coerce_enum_or_str(value: Any, enum_cls: type[Enum], name: str) -> Any:
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, Enum):
        return str(value.value)
    cleaned = _text(value, name)
    try:
        return enum_cls(cleaned)
    except ValueError:
        return cleaned


# ---------------------------------------------------------------------------
# Identifiers
# ---------------------------------------------------------------------------


class LifecycleId(_Identifier):
    """Unique immutable identifier for an instrument lifecycle."""

    __slots__ = ()


class LifecycleEventId(_Identifier):
    """Unique immutable identifier for an individual lifecycle event."""

    __slots__ = ()


# ---------------------------------------------------------------------------
# Metadata, Conditions, Dependencies, Windows, Deadlines, Triggers, Rules
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LifecycleMetadata:
    """Provenance, source attribution, and supporting diagnostic metadata."""

    source_type: str | None = None
    provider_id: str | None = None
    description: str = ""
    sources: tuple[ConventionSource | CalendarProvenance, ...] = ()
    tags: frozenset[str] = frozenset()
    attributes: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_type", _opt_text(self.source_type, "source_type"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        src_tuple = tuple(self.sources)
        if any(not isinstance(s, (ConventionSource, CalendarProvenance)) for s in src_tuple):
            raise TypeError("sources must contain ConventionSource or CalendarProvenance records")
        object.__setattr__(self, "sources", src_tuple)
        if isinstance(self.tags, (str, bytes)):
            raise TypeError("tags must be an iterable of strings, not str/bytes")
        object.__setattr__(self, "tags", frozenset(_text(t, "tag") for t in self.tags))
        object.__setattr__(self, "attributes", _freeze_mapping(self.attributes, "attributes"))


@dataclass(frozen=True, slots=True)
class LifecycleCondition:
    """Contractual or operational condition required before an event or transition applies."""

    condition_id: str
    condition_type: str
    description: str = ""
    required: bool = True
    satisfied: bool | None = None
    evaluated_at: TemporalPoint | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "condition_id", _text(self.condition_id, "condition_id"))
        object.__setattr__(self, "condition_type", _label(self.condition_type, "condition_type"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        if type(self.required) is not bool:
            raise TypeError("required must be a bool")
        if self.satisfied is not None and type(self.satisfied) is not bool:
            raise TypeError("satisfied must be a bool or None")
        object.__setattr__(self, "evaluated_at", _temporal_point(self.evaluated_at, "evaluated_at"))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters))


@dataclass(frozen=True, slots=True)
class LifecycleDependency:
    """Directed relationship between two lifecycle events (e.g., precedes, triggers, requires)."""

    source_event_id: LifecycleEventId
    target_event_id: LifecycleEventId
    relationship: EventRelationship | str = EventRelationship.SAME_CONTRACT
    required: bool = True
    min_lag: timedelta | None = None
    max_lag: timedelta | None = None
    description: str = ""

    def __post_init__(self) -> None:
        src = LifecycleEventId(self.source_event_id)
        tgt = LifecycleEventId(self.target_event_id)
        if src == tgt:
            raise ValueError(f"LifecycleDependency cannot reference the same event {src!r}")
        object.__setattr__(self, "source_event_id", src)
        object.__setattr__(self, "target_event_id", tgt)
        object.__setattr__(
            self,
            "relationship",
            _coerce_enum_or_str(self.relationship, EventRelationship, "relationship"),
        )
        if type(self.required) is not bool:
            raise TypeError("required must be a bool")
        if self.min_lag is not None and not isinstance(self.min_lag, timedelta):
            raise TypeError("min_lag must be a timedelta or None")
        if self.max_lag is not None and not isinstance(self.max_lag, timedelta):
            raise TypeError("max_lag must be a timedelta or None")
        if self.min_lag is not None and self.max_lag is not None and self.min_lag > self.max_lag:
            raise ValueError("min_lag cannot exceed max_lag")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class LifecycleWindow:
    """Permitted temporal interval for a lifecycle activity (trading, notice, exercise, delivery, etc.)."""

    window_id: str
    window_type: LifecycleWindowType | str
    start: TemporalPoint | None = None
    end: TemporalPoint | None = None
    start_boundary: BoundaryPolicy = BoundaryPolicy.INCLUSIVE
    end_boundary: BoundaryPolicy = BoundaryPolicy.INCLUSIVE
    timezone: str | None = None
    calendar_id: str | None = None
    precision: TemporalPrecision | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        object.__setattr__(
            self,
            "window_type",
            _coerce_enum_or_str(self.window_type, LifecycleWindowType, "window_type"),
        )
        st = _temporal_point(self.start, "start")
        en = _temporal_point(self.end, "end")
        if st is not None and en is not None:
            if _compare_same_precision(st, en, label="LifecycleWindow") > 0:
                raise ValueError("LifecycleWindow start cannot follow end")
        object.__setattr__(self, "start", st)
        object.__setattr__(self, "end", en)
        object.__setattr__(self, "start_boundary", BoundaryPolicy(self.start_boundary))
        object.__setattr__(self, "end_boundary", BoundaryPolicy(self.end_boundary))
        object.__setattr__(self, "timezone", _validate_timezone(self.timezone))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.precision is None:
            inferred = (
                TemporalPrecision.DATE
                if (_is_date_only_point(st) or _is_date_only_point(en))
                else TemporalPrecision.MICROSECOND
            )
            object.__setattr__(self, "precision", inferred)
        else:
            object.__setattr__(self, "precision", TemporalPrecision(self.precision))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    @property
    def is_date_only(self) -> bool:
        return self.precision is TemporalPrecision.DATE

    def contains(self, point: date | datetime | UTCTimestamp) -> bool:
        """Check whether ``point`` lies inside this window without fabricating midnight."""
        normalised = _temporal_point(point, "point")
        assert normalised is not None
        if self.start is not None:
            cmp_start = _compare_same_precision(normalised, self.start, label="LifecycleWindow.start")
            if self.start_boundary is BoundaryPolicy.INCLUSIVE and cmp_start < 0:
                return False
            if self.start_boundary is BoundaryPolicy.EXCLUSIVE and cmp_start <= 0:
                return False
        if self.end is not None:
            cmp_end = _compare_same_precision(normalised, self.end, label="LifecycleWindow.end")
            if self.end_boundary is BoundaryPolicy.INCLUSIVE and cmp_end > 0:
                return False
            if self.end_boundary is BoundaryPolicy.EXCLUSIVE and cmp_end >= 0:
                return False
        return True


@dataclass(frozen=True, slots=True)
class LifecycleDeadline:
    """Time-sensitive contractual cutoff or deadline (notice, exercise, nomination, payment)."""

    deadline_id: str
    deadline_at: TemporalPoint
    event_id: LifecycleEventId | None = None
    cutoff_type: CutoffType | str = CutoffType.DATE_ONLY
    timezone: str | None = None
    calendar_id: str | None = None
    precision: TemporalPrecision | None = None
    grace_period: timedelta | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "deadline_id", _text(self.deadline_id, "deadline_id"))
        dt = _temporal_point(self.deadline_at, "deadline_at")
        if dt is None:
            raise ValueError("deadline_at is required")
        object.__setattr__(self, "deadline_at", dt)
        if self.event_id is not None:
            object.__setattr__(self, "event_id", LifecycleEventId(self.event_id))
        object.__setattr__(
            self,
            "cutoff_type",
            _coerce_enum_or_str(self.cutoff_type, CutoffType, "cutoff_type"),
        )
        object.__setattr__(self, "timezone", _validate_timezone(self.timezone))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.precision is None:
            inferred = TemporalPrecision.DATE if _is_date_only_point(dt) else TemporalPrecision.MICROSECOND
            object.__setattr__(self, "precision", inferred)
        else:
            object.__setattr__(self, "precision", TemporalPrecision(self.precision))
        if self.grace_period is not None:
            if not isinstance(self.grace_period, timedelta) or self.grace_period < timedelta(0):
                raise ValueError("grace_period must be a non-negative timedelta")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    @property
    def is_date_only(self) -> bool:
        return _is_date_only_point(self.deadline_at)

    def is_past(self, reference_time: date | datetime | UTCTimestamp) -> bool:
        """Return True if ``reference_time`` is strictly past the deadline (plus optional grace period)."""
        ref = _temporal_point(reference_time, "reference_time")
        assert ref is not None
        limit = self.deadline_at
        if self.grace_period is not None and self.grace_period > timedelta(0):
            if type(limit) is date:
                if self.grace_period.seconds or self.grace_period.microseconds:
                    raise TypeError("Sub-day grace_period requires a timestamp deadline, not a date-only deadline")
                limit = limit + self.grace_period
            else:
                limit = UTCTimestamp(limit.value + self.grace_period)
        return _compare_same_precision(ref, limit, label="LifecycleDeadline") > 0


@dataclass(frozen=True, slots=True)
class LifecycleTrigger:
    """Scheduled or external trigger initiating lifecycle event processing."""

    trigger_id: str
    trigger_kind: LifecycleTriggerType | str
    event_type: LifecycleEventType | ContractEventType | str
    triggered_at: TemporalPoint | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    source_id: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "trigger_id", _text(self.trigger_id, "trigger_id"))
        object.__setattr__(self, "trigger_kind", _coerce_trigger_type(self.trigger_kind, "trigger_kind"))
        object.__setattr__(self, "event_type", _coerce_event_type(self.event_type, "event_type"))
        object.__setattr__(self, "triggered_at", _temporal_point(self.triggered_at, "triggered_at"))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "source_id", _opt_text(self.source_id, "source_id"))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters))


@dataclass(frozen=True, slots=True)
class LifecycleRule:
    """Declarative rule governing how a lifecycle event is generated or amended."""

    rule_id: str
    event_type: LifecycleEventType | ContractEventType | str
    version: str = "1.0.0"
    calendar_id: str | None = None
    anchor_type: str | None = None
    offset_days: int = 0
    cutoff_type: CutoffType | str = CutoffType.DATE_ONLY
    amendment_policy: AmendmentPolicy | str = AmendmentPolicy.FREEZE_UNLESS_OFFICIAL_OVERRIDE
    specification_version: SpecificationVersion | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _text(self.rule_id, "rule_id"))
        object.__setattr__(self, "event_type", _coerce_event_type(self.event_type, "event_type"))
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "anchor_type", _opt_text(self.anchor_type, "anchor_type"))
        if isinstance(self.offset_days, bool) or not isinstance(self.offset_days, int):
            raise TypeError("offset_days must be an int")
        object.__setattr__(
            self,
            "cutoff_type",
            _coerce_enum_or_str(self.cutoff_type, CutoffType, "cutoff_type"),
        )
        object.__setattr__(
            self,
            "amendment_policy",
            _coerce_enum_or_str(self.amendment_policy, AmendmentPolicy, "amendment_policy"),
        )
        if self.specification_version is not None:
            object.__setattr__(
                self,
                "specification_version",
                SpecificationVersion(self.specification_version),
            )
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters))


# ---------------------------------------------------------------------------
# Core LifecycleEvent (preserving all 6 timestamps & date-only precision)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleEvent:
    """Individual contractual or market lifecycle event.

    Preserves six distinct temporal dimensions without conflation:
    - ``scheduled_at``: when the event is expected to occur.
    - ``effective_at``: when contractual consequences apply.
    - ``occurred_at``: when the event actually happened.
    - ``published_at``: when information about the event was made public.
    - ``recorded_at``: when the event entered the user's system.
    - ``processed_at``: when Commodex processed the event.

    Date-only timestamps are preserved as exact ``datetime.date`` objects and
    never converted into fabricated midnight timestamps.
    """

    event_id: LifecycleEventId
    instrument_id: InstrumentId
    event_type: LifecycleEventType | ContractEventType | str
    status: LifecycleEventStatus | EventResolutionStatus | str
    scheduled_at: TemporalPoint | None = None
    effective_at: TemporalPoint | None = None
    occurred_at: TemporalPoint | None = None
    published_at: TemporalPoint | None = None
    recorded_at: TemporalPoint | None = None
    processed_at: TemporalPoint | None = None
    precision: TemporalPrecision | None = None
    timezone: str | None = None
    calendar_id: str | None = None
    rule_id: str | None = None
    specification_version: SpecificationVersion | None = None
    dependencies: tuple[LifecycleEventId, ...] = ()
    dependency_links: tuple[LifecycleDependency, ...] = ()
    conditions: tuple[LifecycleCondition, ...] = ()
    window: LifecycleWindow | None = None
    deadline: LifecycleDeadline | None = None
    supersedes_event_id: LifecycleEventId | None = None
    metadata: LifecycleMetadata | None = None
    payload: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        eid = LifecycleEventId(self.event_id)
        object.__setattr__(self, "event_id", eid)
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "event_type", _coerce_event_type(self.event_type, "event_type"))
        object.__setattr__(self, "status", _coerce_event_status(self.status, "status"))

        # Normalise all 6 distinct timestamps while strictly retaining date-only precision
        sched = _temporal_point(self.scheduled_at, "scheduled_at")
        eff = _temporal_point(self.effective_at, "effective_at")
        occ = _temporal_point(self.occurred_at, "occurred_at")
        pub = _temporal_point(self.published_at, "published_at")
        rec = _temporal_point(self.recorded_at, "recorded_at")
        proc = _temporal_point(self.processed_at, "processed_at")
        object.__setattr__(self, "scheduled_at", sched)
        object.__setattr__(self, "effective_at", eff)
        object.__setattr__(self, "occurred_at", occ)
        object.__setattr__(self, "published_at", pub)
        object.__setattr__(self, "recorded_at", rec)
        object.__setattr__(self, "processed_at", proc)

        if self.precision is None:
            primary = occ if occ is not None else (eff if eff is not None else sched)
            inferred = TemporalPrecision.DATE if _is_date_only_point(primary) else TemporalPrecision.MICROSECOND
            object.__setattr__(self, "precision", inferred)
        else:
            object.__setattr__(self, "precision", TemporalPrecision(self.precision))

        object.__setattr__(self, "timezone", _validate_timezone(self.timezone))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "rule_id", _opt_text(self.rule_id, "rule_id"))
        if self.specification_version is not None:
            object.__setattr__(
                self,
                "specification_version",
                SpecificationVersion(self.specification_version),
            )

        if isinstance(self.dependencies, (str, bytes)):
            raise TypeError("dependencies must be a collection of LifecycleEventId values")
        dep_ids = tuple(LifecycleEventId(d) for d in self.dependencies)
        if eid in dep_ids:
            raise ValueError(f"LifecycleEvent {eid!r} cannot depend on itself")
        if len(set(dep_ids)) != len(dep_ids):
            raise ValueError("Duplicate event_id in dependencies")
        object.__setattr__(self, "dependencies", dep_ids)

        links = tuple(self.dependency_links)
        if any(not isinstance(link, LifecycleDependency) for link in links):
            raise TypeError("dependency_links must contain LifecycleDependency instances")
        object.__setattr__(self, "dependency_links", links)

        conds = tuple(self.conditions)
        if any(not isinstance(c, LifecycleCondition) for c in conds):
            raise TypeError("conditions must contain LifecycleCondition instances")
        object.__setattr__(self, "conditions", conds)

        if self.window is not None and not isinstance(self.window, LifecycleWindow):
            raise TypeError("window must be a LifecycleWindow or None")
        if self.deadline is not None and not isinstance(self.deadline, LifecycleDeadline):
            raise TypeError("deadline must be a LifecycleDeadline or None")

        if self.supersedes_event_id is not None:
            sup = LifecycleEventId(self.supersedes_event_id)
            if sup == eid:
                raise ValueError(f"LifecycleEvent {eid!r} cannot supersede itself")
            object.__setattr__(self, "supersedes_event_id", sup)

        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")
        object.__setattr__(self, "payload", _freeze_mapping(self.payload, "payload"))

    @property
    def primary_time(self) -> TemporalPoint | None:
        """Most authoritative contractual event time: occurred > effective > scheduled."""
        if self.occurred_at is not None:
            return self.occurred_at
        if self.effective_at is not None:
            return self.effective_at
        return self.scheduled_at

    @property
    def is_date_only(self) -> bool:
        return self.precision is TemporalPrecision.DATE

    @property
    def timestamps(self) -> dict[str, TemporalPoint | None]:
        """Return all six distinct temporal dimensions without conflating them."""
        return {
            "scheduled_at": self.scheduled_at,
            "effective_at": self.effective_at,
            "occurred_at": self.occurred_at,
            "published_at": self.published_at,
            "recorded_at": self.recorded_at,
            "processed_at": self.processed_at,
        }

    def is_known_at(self, as_of: date | datetime | UTCTimestamp) -> bool:
        """Check point-in-time knowledge visibility using ``published_at`` and ``recorded_at``."""
        cutoff = _temporal_point(as_of, "as_of")
        assert cutoff is not None
        for ts in (self.published_at, self.recorded_at):
            if ts is None:
                continue
            if type(ts) is date and isinstance(cutoff, UTCTimestamp):
                if ts > cutoff.value.date():
                    return False
            elif isinstance(ts, UTCTimestamp) and type(cutoff) is date:
                if ts.value.date() > cutoff:
                    return False
            elif _compare_same_precision(ts, cutoff, label="is_known_at") > 0:
                return False
        return True


# ---------------------------------------------------------------------------
# Schedule, Context, State, Transition, Result, Revision, Snapshot, Reference
# ---------------------------------------------------------------------------


def _event_sort_key(event: LifecycleEvent) -> tuple[int, str, str]:
    pt = event.primary_time
    if pt is None:
        return (1, "", str(event.event_id))
    iso = pt.isoformat()
    return (0, iso, str(event.event_id))


@dataclass(frozen=True, slots=True)
class LifecycleSchedule:
    """Immutable, deterministically ordered collection of scheduled lifecycle events."""

    schedule_id: str
    lifecycle_id: LifecycleId
    instrument_id: InstrumentId
    events: tuple[LifecycleEvent, ...] = ()
    windows: tuple[LifecycleWindow, ...] = ()
    deadlines: tuple[LifecycleDeadline, ...] = ()
    as_of: UTCTimestamp | None = None
    specification_version: SpecificationVersion | None = None
    calendar_versions: Mapping[str, str] = field(default_factory=dict)
    completeness: LifecycleCompleteness = LifecycleCompleteness.COMPLETE
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "lifecycle_id", LifecycleId(self.lifecycle_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        ev_tuple = tuple(self.events)
        if any(not isinstance(e, LifecycleEvent) for e in ev_tuple):
            raise TypeError("events must contain LifecycleEvent instances")
        seen_ids: set[LifecycleEventId] = set()
        for e in ev_tuple:
            if e.event_id in seen_ids:
                raise ValueError(f"Duplicate event_id {e.event_id!r} in LifecycleSchedule")
            seen_ids.add(e.event_id)
        from .events.ordering import order_events

        try:
            ordered_events = order_events(ev_tuple)
        except ValueError:
            ordered_events = tuple(sorted(ev_tuple, key=_event_sort_key))
        object.__setattr__(self, "events", ordered_events)

        win_tuple = tuple(self.windows)
        if any(not isinstance(w, LifecycleWindow) for w in win_tuple):
            raise TypeError("windows must contain LifecycleWindow instances")
        object.__setattr__(self, "windows", win_tuple)

        dl_tuple = tuple(self.deadlines)
        if any(not isinstance(d, LifecycleDeadline) for d in dl_tuple):
            raise TypeError("deadlines must contain LifecycleDeadline instances")
        object.__setattr__(self, "deadlines", dl_tuple)

        object.__setattr__(self, "as_of", _utc_instant(self.as_of, "as_of"))
        if self.specification_version is not None:
            object.__setattr__(
                self,
                "specification_version",
                SpecificationVersion(self.specification_version),
            )
        if not isinstance(self.calendar_versions, Mapping):
            raise TypeError("calendar_versions must be a mapping")
        frozen_cals = MappingProxyType(
            {_text(str(k), "calendar_id"): _text(str(v), "calendar_version") for k, v in sorted(self.calendar_versions.items())}
        )
        object.__setattr__(self, "calendar_versions", frozen_cals)
        object.__setattr__(self, "completeness", LifecycleCompleteness(self.completeness))
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")

    def get_event(self, event_id: LifecycleEventId | str) -> LifecycleEvent | None:
        target = LifecycleEventId(event_id)
        for ev in self.events:
            if ev.event_id == target:
                return ev
        return None

    def events_by_type(self, event_type: LifecycleEventType | ContractEventType | str) -> tuple[LifecycleEvent, ...]:
        target = _coerce_event_type(event_type, "event_type")
        return tuple(ev for ev in self.events if ev.event_type == target)

    def known_as_of(self, as_of: date | datetime | UTCTimestamp) -> tuple[LifecycleEvent, ...]:
        return tuple(ev for ev in self.events if ev.is_known_at(as_of))


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleContext:
    """Contextual information required for lifecycle event generation, resolution, and processing."""

    lifecycle_id: LifecycleId | None = None
    instrument_id: InstrumentId | None = None
    product_id: ProductId | None = None
    contract_id: ContractId | None = None
    contract_reference: str | None = None
    commodity_id: CommodityId | None = None
    trade_date: date | None = None
    contract_month: YearMonth | str | None = None
    delivery_period: DeliveryPeriod | DateRange | None = None
    specification_reference: SpecificationReference | None = None
    specification_version: SpecificationVersion | None = None
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    processing_time: UTCTimestamp | None = None
    timezone: str | None = None
    calendar_ids: tuple[str, ...] = ()
    calendar_versions: Mapping[str, str] = field(default_factory=dict)
    calendar_registry: Any | None = None
    convention_registry: Any | None = None
    specification_registry: Any | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr, cls in (
            ("lifecycle_id", LifecycleId),
            ("instrument_id", InstrumentId),
            ("product_id", ProductId),
            ("contract_id", ContractId),
            ("commodity_id", CommodityId),
            ("specification_version", SpecificationVersion),
        ):
            val = getattr(self, attr)
            if val is not None:
                object.__setattr__(self, attr, cls(val))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        if self.trade_date is not None and type(self.trade_date) is not date:
            raise TypeError("trade_date must be an exact civil date")
        if self.contract_month is not None:
            if isinstance(self.contract_month, YearMonth):
                cm = self.contract_month
            elif isinstance(self.contract_month, str):
                parts = self.contract_month.strip().split("-")
                if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
                    raise ValueError(
                        f"contract_month string must use 'YYYY-MM' format, got {self.contract_month!r}"
                    )
                cm = YearMonth(int(parts[0]), int(parts[1]))
            else:
                raise TypeError("contract_month must be a YearMonth or 'YYYY-MM' string")
            object.__setattr__(self, "contract_month", cm)
        if self.delivery_period is not None and not isinstance(
            self.delivery_period, (DeliveryPeriod, DateRange)
        ):
            raise TypeError("delivery_period must be a DeliveryPeriod, DateRange, or None")
        if self.specification_reference is not None and not isinstance(
            self.specification_reference, SpecificationReference
        ):
            raise TypeError("specification_reference must be a SpecificationReference or None")
        if self.effective_date is not None and type(self.effective_date) is not date:
            raise TypeError("effective_date must be an exact civil date")
        object.__setattr__(self, "as_of", _utc_instant(self.as_of, "as_of"))
        object.__setattr__(self, "processing_time", _utc_instant(self.processing_time, "processing_time"))
        object.__setattr__(self, "timezone", _validate_timezone(self.timezone))
        if isinstance(self.calendar_ids, (str, bytes)):
            raise TypeError("calendar_ids must be an iterable of calendar ID strings")
        object.__setattr__(self, "calendar_ids", tuple(_text(c, "calendar_id") for c in self.calendar_ids))
        if not isinstance(self.calendar_versions, Mapping):
            raise TypeError("calendar_versions must be a mapping")
        object.__setattr__(
            self,
            "calendar_versions",
            MappingProxyType(
                {_text(str(k), "calendar_id"): _text(str(v), "calendar_version") for k, v in sorted(self.calendar_versions.items())}
            ),
        )
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters))

    def with_overrides(self, **changes: Any) -> Self:
        """Return a new detached context with selected fields updated."""
        return replace(self, **changes)


@dataclass(frozen=True, slots=True)
class LifecycleState:
    """Current lifecycle state of an instrument at a point in time."""

    lifecycle_id: LifecycleId
    instrument_id: InstrumentId
    state: CalendarLifecycleState | str
    as_of: UTCTimestamp | None = None
    effective_at: TemporalPoint | None = None
    entered_at: TemporalPoint | None = None
    active_event_ids: tuple[LifecycleEventId, ...] = ()
    completed_event_ids: tuple[LifecycleEventId, ...] = ()
    pending_event_ids: tuple[LifecycleEventId, ...] = ()
    specification_version: SpecificationVersion | None = None
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "lifecycle_id", LifecycleId(self.lifecycle_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(
            self,
            "state",
            _coerce_enum_or_str(self.state, CalendarLifecycleState, "state"),
        )
        object.__setattr__(self, "as_of", _utc_instant(self.as_of, "as_of"))
        object.__setattr__(self, "effective_at", _temporal_point(self.effective_at, "effective_at"))
        object.__setattr__(self, "entered_at", _temporal_point(self.entered_at, "entered_at"))
        for attr in ("active_event_ids", "completed_event_ids", "pending_event_ids"):
            raw = getattr(self, attr)
            if isinstance(raw, (str, bytes)):
                raise TypeError(f"{attr} must be a collection of LifecycleEventId values")
            object.__setattr__(self, attr, tuple(LifecycleEventId(x) for x in raw))
        if self.specification_version is not None:
            object.__setattr__(
                self,
                "specification_version",
                SpecificationVersion(self.specification_version),
            )
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")


@dataclass(frozen=True, slots=True)
class LifecycleTransition:
    """Recorded state transition between two lifecycle states."""

    transition_id: str
    lifecycle_id: LifecycleId
    instrument_id: InstrumentId
    from_state: CalendarLifecycleState | str
    to_state: CalendarLifecycleState | str
    trigger_event_id: LifecycleEventId | None = None
    effective_at: TemporalPoint | None = None
    occurred_at: TemporalPoint | None = None
    recorded_at: UTCTimestamp | None = None
    processed_at: UTCTimestamp | None = None
    reason: str = ""
    conditions: tuple[LifecycleCondition, ...] = ()
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "transition_id", _text(self.transition_id, "transition_id"))
        object.__setattr__(self, "lifecycle_id", LifecycleId(self.lifecycle_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(
            self,
            "from_state",
            _coerce_enum_or_str(self.from_state, CalendarLifecycleState, "from_state"),
        )
        object.__setattr__(
            self,
            "to_state",
            _coerce_enum_or_str(self.to_state, CalendarLifecycleState, "to_state"),
        )
        if self.trigger_event_id is not None:
            object.__setattr__(self, "trigger_event_id", LifecycleEventId(self.trigger_event_id))
        object.__setattr__(self, "effective_at", _temporal_point(self.effective_at, "effective_at"))
        object.__setattr__(self, "occurred_at", _temporal_point(self.occurred_at, "occurred_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "processed_at", _utc_instant(self.processed_at, "processed_at"))
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")
        conds = tuple(self.conditions)
        if any(not isinstance(c, LifecycleCondition) for c in conds):
            raise TypeError("conditions must contain LifecycleCondition instances")
        object.__setattr__(self, "conditions", conds)
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")


@dataclass(frozen=True, slots=True)
class LifecycleResult:
    """Structured outcome of processing a lifecycle event."""

    result_id: str
    lifecycle_id: LifecycleId
    instrument_id: InstrumentId
    event: LifecycleEvent
    prior_state: LifecycleState | None = None
    new_state: LifecycleState | None = None
    transitions: tuple[LifecycleTransition, ...] = ()
    generated_events: tuple[LifecycleEvent, ...] = ()
    obligations: tuple[object, ...] = ()
    processed_at: UTCTimestamp | None = None
    warnings: tuple[str, ...] = ()
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "result_id", _text(self.result_id, "result_id"))
        object.__setattr__(self, "lifecycle_id", LifecycleId(self.lifecycle_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        if not isinstance(self.event, LifecycleEvent):
            raise TypeError("event must be a LifecycleEvent")
        if self.prior_state is not None and not isinstance(self.prior_state, LifecycleState):
            raise TypeError("prior_state must be a LifecycleState or None")
        if self.new_state is not None and not isinstance(self.new_state, LifecycleState):
            raise TypeError("new_state must be a LifecycleState or None")
        trans = tuple(self.transitions)
        if any(not isinstance(t, LifecycleTransition) for t in trans):
            raise TypeError("transitions must contain LifecycleTransition instances")
        object.__setattr__(self, "transitions", trans)
        gen = tuple(self.generated_events)
        if any(not isinstance(e, LifecycleEvent) for e in gen):
            raise TypeError("generated_events must contain LifecycleEvent instances")
        object.__setattr__(self, "generated_events", gen)
        object.__setattr__(self, "obligations", tuple(self.obligations))
        object.__setattr__(self, "processed_at", _utc_instant(self.processed_at, "processed_at"))
        object.__setattr__(self, "warnings", tuple(str(w) for w in self.warnings))
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")


@dataclass(frozen=True, slots=True)
class LifecycleRevision:
    """Immutable amendment or retrospective correction to an existing lifecycle."""

    revision_id: str
    lifecycle_id: LifecycleId
    instrument_id: InstrumentId
    version: str
    supersedes_revision_id: str | None = None
    amendment_policy: AmendmentPolicy | str = AmendmentPolicy.EXPLICIT_OVERRIDE_ONLY
    affected_event_ids: tuple[LifecycleEventId, ...] = ()
    changes: Mapping[str, object] = field(default_factory=dict)
    effective_at: TemporalPoint | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    processed_at: UTCTimestamp | None = None
    reason: str = ""
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        rid = _text(self.revision_id, "revision_id")
        object.__setattr__(self, "revision_id", rid)
        object.__setattr__(self, "lifecycle_id", LifecycleId(self.lifecycle_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "version", _text(self.version, "version"))
        sup = _opt_text(self.supersedes_revision_id, "supersedes_revision_id")
        if sup == rid:
            raise ValueError(f"LifecycleRevision {rid!r} cannot supersede itself")
        object.__setattr__(self, "supersedes_revision_id", sup)
        object.__setattr__(
            self,
            "amendment_policy",
            _coerce_enum_or_str(self.amendment_policy, AmendmentPolicy, "amendment_policy"),
        )
        if isinstance(self.affected_event_ids, (str, bytes)):
            raise TypeError("affected_event_ids must be a collection of LifecycleEventId values")
        object.__setattr__(
            self,
            "affected_event_ids",
            tuple(LifecycleEventId(eid) for eid in self.affected_event_ids),
        )
        object.__setattr__(self, "changes", _freeze_mapping(self.changes, "changes"))
        object.__setattr__(self, "effective_at", _temporal_point(self.effective_at, "effective_at"))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "processed_at", _utc_instant(self.processed_at, "processed_at"))
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")


@dataclass(frozen=True, slots=True)
class LifecycleSnapshot:
    """Immutable, fingerprinted historical lifecycle state for auditability and replay."""

    snapshot_id: str
    lifecycle_id: LifecycleId
    instrument_id: InstrumentId
    state: LifecycleState
    as_of: UTCTimestamp
    schedule: LifecycleSchedule | None = None
    events: tuple[LifecycleEvent, ...] = ()
    transitions: tuple[LifecycleTransition, ...] = ()
    revisions: tuple[LifecycleRevision, ...] = ()
    captured_at: UTCTimestamp | None = None
    specification_version: SpecificationVersion | None = None
    fingerprint: str = ""
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "snapshot_id", _text(self.snapshot_id, "snapshot_id"))
        object.__setattr__(self, "lifecycle_id", LifecycleId(self.lifecycle_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        if not isinstance(self.state, LifecycleState):
            raise TypeError("state must be a LifecycleState")
        as_of_ts = _utc_instant(self.as_of, "as_of")
        if as_of_ts is None:
            raise ValueError("as_of is required on LifecycleSnapshot")
        object.__setattr__(self, "as_of", as_of_ts)
        if self.schedule is not None and not isinstance(self.schedule, LifecycleSchedule):
            raise TypeError("schedule must be a LifecycleSchedule or None")
        ev_tuple = tuple(sorted(self.events, key=_event_sort_key))
        if any(not isinstance(e, LifecycleEvent) for e in ev_tuple):
            raise TypeError("events must contain LifecycleEvent instances")
        object.__setattr__(self, "events", ev_tuple)
        tr_tuple = tuple(self.transitions)
        if any(not isinstance(t, LifecycleTransition) for t in tr_tuple):
            raise TypeError("transitions must contain LifecycleTransition instances")
        object.__setattr__(self, "transitions", tr_tuple)
        rev_tuple = tuple(self.revisions)
        if any(not isinstance(r, LifecycleRevision) for r in rev_tuple):
            raise TypeError("revisions must contain LifecycleRevision instances")
        object.__setattr__(self, "revisions", rev_tuple)
        object.__setattr__(self, "captured_at", _utc_instant(self.captured_at, "captured_at"))
        if self.specification_version is not None:
            object.__setattr__(
                self,
                "specification_version",
                SpecificationVersion(self.specification_version),
            )
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")
        if not self.fingerprint:
            fp_payload = {
                "snapshot_id": self.snapshot_id,
                "lifecycle_id": str(self.lifecycle_id),
                "instrument_id": str(self.instrument_id),
                "state": str(self.state.state.value if isinstance(self.state.state, Enum) else self.state.state),
                "as_of": self.as_of.isoformat(),
                "events": [
                    (
                        str(e.event_id),
                        str(e.event_type.value if isinstance(e.event_type, Enum) else e.event_type),
                        str(e.status.value if isinstance(e.status, Enum) else e.status),
                        {k: (v.isoformat() if v is not None else None) for k, v in e.timestamps.items()},
                    )
                    for e in ev_tuple
                ],
                "transitions": [t.transition_id for t in tr_tuple],
                "revisions": [r.revision_id for r in rev_tuple],
                "specification_version": str(self.specification_version) if self.specification_version else None,
            }
            object.__setattr__(self, "fingerprint", _lifecycle_hash(fp_payload))


@dataclass(frozen=True, slots=True)
class LifecycleReference:
    """Versioned reference to an external or registered lifecycle definition."""

    lifecycle_id: LifecycleId
    version: str | None = None
    instrument_id: InstrumentId | None = None
    provider_id: str | None = None
    effective_date: date | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "lifecycle_id", LifecycleId(self.lifecycle_id))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        if self.instrument_id is not None:
            object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        if self.effective_date is not None and type(self.effective_date) is not date:
            raise TypeError("effective_date must be an exact civil date")
