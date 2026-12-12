"""Immutable contractual facts; neither market forecasts nor roll instructions."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from hashlib import sha256
from types import MappingProxyType

from ..types import UTCTimestamp
from .enums import *


class LifecycleError(ValueError):
    """Invalid contractual definition or inconsistent calculation."""


class MissingLifecycleInput(LifecycleError):
    """A specified dependency is unavailable at the information cutoff."""


def instant(value):
    return value if isinstance(value, UTCTimestamp) else UTCTimestamp(value)


def temporal(value):
    if type(value) is date or isinstance(value, UTCTimestamp):
        return value
    if type(value) is datetime:
        return instant(value)
    raise TypeError("Expected a date or an absolute timestamp.")


def _wire(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UTCTimestamp):
        return value.isoformat()
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return (value.days * 86400 + value.seconds) * 1000000 + value.microseconds
    if isinstance(value, Mapping):
        return {
            str(k): _wire(v)
            for k, v in sorted(value.items(), key=lambda item: str(item[0]))
        }
    if isinstance(value, (tuple, list)):
        return [_wire(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(
            (_wire(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True)
        )
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise LifecycleError("Nonfinite lifecycle values are forbidden.")
        return {"decimal": str(value)}
    if type(value) is float:
        if not math.isfinite(value):
            raise LifecycleError("Nonfinite lifecycle values are forbidden.")
        return value
    if is_dataclass(value):
        return {
            f.name: _wire(getattr(value, f.name))
            for f in fields(value)
            if not (
                type(value).__name__ == "ContractLifecycle" and f.name == "content_hash"
            )
        }
    if value is None or type(value) in (str, bool, int):
        return value
    raise TypeError(f"Unsupported lifecycle hash value: {type(value).__name__}")


def content_hash(value):
    return sha256(
        json.dumps(
            _wire(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode()
    ).hexdigest()


def _text(value):
    if type(value) is not str or not value.strip():
        raise LifecycleError("Identifiers must be nonempty strings.")
    return value


def _freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(child) for key, child in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(_freeze(child) for child in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze(child) for child in value)
    if is_dataclass(value):
        if not value.__dataclass_params__.frozen:
            raise TypeError("Lifecycle records require immutable nested records.")
        # Core calendar records already validate/freeze their own fields.
        return value
    _wire(value)
    return value


@dataclass(frozen=True, slots=True)
class ContractReference:
    contract_id: str
    product_id: str
    tenor: object
    instrument_type: InstrumentType = InstrumentType.FUTURES
    exchange_id: str | None = None
    venue_id: str | None = None
    underlying_contract_ids: tuple[str, ...] = ()
    listing_version: str | None = None

    def __post_init__(self):
        _text(self.contract_id)
        _text(self.product_id)
        object.__setattr__(
            self, "instrument_type", InstrumentType.from_wire(self.instrument_type)
        )
        object.__setattr__(
            self,
            "underlying_contract_ids",
            tuple(_text(v) for v in self.underlying_contract_ids),
        )
        from ..tenors import tenor_to_date_range

        tenor_to_date_range(self.tenor)


@dataclass(frozen=True, slots=True)
class EventReference:
    event_type: ContractEventType
    contract_id: str | None = None
    relationship: EventRelationship = EventRelationship.SAME_CONTRACT
    occurrence_index: int = 0
    external_key: str | None = None

    def __post_init__(self):
        object.__setattr__(
            self, "event_type", ContractEventType.from_wire(self.event_type)
        )
        object.__setattr__(
            self, "relationship", EventRelationship.from_wire(self.relationship)
        )
        if type(self.occurrence_index) is not int or self.occurrence_index < 0:
            raise LifecycleError("Invalid occurrence index.")
        if self.relationship == EventRelationship.EXTERNAL and not self.external_key:
            raise LifecycleError("External reference needs an external_key.")


@dataclass(frozen=True, slots=True)
class ContractAnchor:
    anchor_type: AnchorType = AnchorType.CONTRACT_MONTH_START
    value: date | UTCTimestamp | None = None
    event: EventReference | None = None
    key: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "anchor_type", AnchorType.from_wire(self.anchor_type))
        if self.value is not None:
            object.__setattr__(self, "value", temporal(self.value))
        if (
            self.anchor_type in (AnchorType.EXPLICIT_DATE, AnchorType.TRADE_TIMESTAMP)
            and self.value is None
        ):
            raise LifecycleError("Explicit anchors require a value.")
        if (
            self.anchor_type in (AnchorType.CONTRACT_EVENT, AnchorType.UNDERLYING_EVENT)
            and self.event is None
        ):
            raise LifecycleError("Event anchors require an EventReference.")


@dataclass(frozen=True, slots=True)
class CutoffRule:
    cutoff_type: CutoffType = CutoffType.DATE_ONLY
    local_time: time | None = None
    timezone: str | None = None
    offset: timedelta | None = None
    timestamp: UTCTimestamp | None = None
    reference: EventReference | None = None
    delta: timedelta = timedelta()
    source_key: str | None = None
    ambiguous: str = "raise"
    nonexistent: str = "raise"

    def __post_init__(self):
        object.__setattr__(self, "cutoff_type", CutoffType.from_wire(self.cutoff_type))
        if self.timestamp is not None:
            object.__setattr__(self, "timestamp", instant(self.timestamp))
        if not isinstance(self.delta, timedelta):
            raise TypeError("Cutoff displacement must be timedelta.")
        if self.local_time is not None and (
            type(self.local_time) is not time or self.local_time.tzinfo is not None
        ):
            raise LifecycleError("Cutoff clock time must be timezone-naive.")
        if (
            self.cutoff_type
            in (
                CutoffType.FIXED_LOCAL_TIME,
                CutoffType.FIXED_UTC_TIME,
                CutoffType.FIXED_OFFSET_TIME,
            )
            and self.local_time is None
        ):
            raise LifecycleError("Fixed-time cutoff requires a clock time.")
        if self.cutoff_type == CutoffType.FIXED_LOCAL_TIME:
            from zoneinfo import ZoneInfo

            if not self.timezone:
                raise LifecycleError("Local cutoff requires a timezone.")
            ZoneInfo(self.timezone)
        if self.cutoff_type == CutoffType.FIXED_OFFSET_TIME and not isinstance(
            self.offset, timedelta
        ):
            raise LifecycleError(
                "Fixed-offset cutoff requires an explicit timedelta offset."
            )
        if self.cutoff_type == CutoffType.EXPLICIT_TIMESTAMP and self.timestamp is None:
            raise LifecycleError("Missing explicit cutoff timestamp.")
        if (
            self.cutoff_type
            in (CutoffType.RELATIVE_TIMESTAMP, CutoffType.UNDERLYING_EVENT)
            and self.reference is None
        ):
            raise LifecycleError("Relative cutoff requires an event reference.")
        if (
            self.cutoff_type
            in (
                CutoffType.SESSION_OPEN,
                CutoffType.SESSION_CLOSE,
                CutoffType.SETTLEMENT_WINDOW_START,
                CutoffType.SETTLEMENT_WINDOW_END,
                CutoffType.CLEARING_WINDOW_END,
                CutoffType.AUCTION_EVENT,
            )
            and not self.source_key
        ):
            raise LifecycleError(
                "Adapter-supplied cutoffs require an explicit source_key."
            )


@dataclass(frozen=True, slots=True)
class ContractDateRule:
    rule_id: str
    product_id: str
    event_type: ContractEventType
    anchor: ContractAnchor = field(default_factory=ContractAnchor)
    calculation: object | None = None
    cutoff: CutoffRule = field(default_factory=CutoffRule)
    calendar_id: str | None = None
    version: str = "1"
    effective_from: date = date.min
    effective_to: date | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    applicability: EventApplicability = EventApplicability.REQUIRED
    amendment_policy: AmendmentPolicy = AmendmentPolicy.RECALCULATE
    dependencies: tuple[EventReference, ...] = ()
    named_dependencies: tuple[tuple[str, EventReference], ...] = ()
    occurrence_index: int = 0
    provenance: tuple[object, ...] = ()
    verification_status: str = "unverified"
    is_projected: bool = False
    tenor_types: tuple[str, ...] = ()

    def __post_init__(self):
        _text(self.rule_id)
        _text(self.product_id)
        _text(self.version)
        for name, enum in (
            ("event_type", ContractEventType),
            ("applicability", EventApplicability),
            ("amendment_policy", AmendmentPolicy),
        ):
            object.__setattr__(self, name, enum.from_wire(getattr(self, name)))
        for name in ("published_at", "recorded_at"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        if (
            type(self.effective_from) is not date
            or self.effective_to is not None
            and (
                type(self.effective_to) is not date
                or self.effective_to <= self.effective_from
            )
        ):
            raise LifecycleError("Invalid half-open rule effective period.")
        if type(self.occurrence_index) is not int or self.occurrence_index < 0:
            raise LifecycleError("Invalid occurrence index.")
        if type(self.is_projected) is not bool:
            raise TypeError("is_projected must be bool.")
        object.__setattr__(self, "dependencies", tuple(self.dependencies))
        object.__setattr__(
            self, "tenor_types", tuple(_text(v) for v in self.tenor_types)
        )
        if self.verification_status not in (
            "unverified",
            "synthetic",
            "independently_verified",
            "official_reference_verified",
        ):
            raise LifecycleError("Unknown rule verification tier.")
        object.__setattr__(
            self, "named_dependencies", tuple(tuple(v) for v in self.named_dependencies)
        )
        names = [name for name, ref in self.named_dependencies]
        if len(names) != len(set(names)) or any(
            not isinstance(ref, EventReference) for name, ref in self.named_dependencies
        ):
            raise LifecycleError("Invalid named event dependencies.")
        for name in names:
            _text(name)
        object.__setattr__(self, "provenance", _freeze(self.provenance))
        if any(not isinstance(v, EventReference) for v in self.dependencies):
            raise TypeError("Dependencies require EventReference records.")
        if self.calculation is not None:
            from ..date_rules import validate_rule

            validate_rule(self.calculation)


@dataclass(frozen=True, slots=True)
class ExternalEventRecord:
    key: str
    value: date | UTCTimestamp
    published_at: UTCTimestamp
    recorded_at: UTCTimestamp
    status: EventResolutionStatus = EventResolutionStatus.CONFIRMED
    provenance: tuple[object, ...] = ()
    observed_at: UTCTimestamp | None = None

    def __post_init__(self):
        _text(self.key)
        object.__setattr__(self, "value", temporal(self.value))
        for name in ("published_at", "recorded_at"):
            object.__setattr__(self, name, instant(getattr(self, name)))
        object.__setattr__(self, "status", EventResolutionStatus.from_wire(self.status))
        object.__setattr__(self, "provenance", _freeze(self.provenance))
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", instant(self.observed_at))
            if self.observed_at > self.published_at:
                raise LifecycleError(
                    "An actual observation cannot be published before it occurred."
                )


@dataclass(frozen=True, slots=True)
class ContractEvent:
    contract_id: str
    event_type: ContractEventType
    occurrence_index: int
    value: date | UTCTimestamp | None
    applicability: EventApplicability
    status: EventResolutionStatus
    rule_id: str
    rule_version: str
    calendar_versions: tuple[tuple[str, str], ...] = ()
    trace: tuple[object, ...] = ()
    provenance: tuple[object, ...] = ()
    warnings: tuple[str, ...] = ()
    timezone: str | None = None
    timezone_version: str | None = None
    event_date: date | None = None

    def __post_init__(self):
        _text(self.contract_id)
        _text(self.rule_id)
        _text(self.rule_version)
        for name, enum in (
            ("event_type", ContractEventType),
            ("applicability", EventApplicability),
            ("status", EventResolutionStatus),
        ):
            object.__setattr__(self, name, enum.from_wire(getattr(self, name)))
        if type(self.occurrence_index) is not int or self.occurrence_index < 0:
            raise LifecycleError("Invalid occurrence index.")
        if self.value is not None:
            object.__setattr__(self, "value", temporal(self.value))
        if self.event_date is not None and type(self.event_date) is not date:
            raise TypeError("event_date must be a date.")
        for name in ("calendar_versions", "trace", "provenance", "warnings"):
            object.__setattr__(self, name, _freeze(tuple(getattr(self, name))))
        if (
            self.status
            in (
                EventResolutionStatus.UNRESOLVED,
                EventResolutionStatus.UNAVAILABLE,
                EventResolutionStatus.CANCELLED,
                EventResolutionStatus.WITHDRAWN,
            )
            and self.value is not None
        ):
            raise LifecycleError(
                "Unavailable events cannot carry a usable contractual value."
            )

    @property
    def precision(self):
        return (
            TemporalPrecision.DATE
            if type(self.value) is date
            else (TemporalPrecision.MICROSECOND if self.value is not None else None)
        )


@dataclass(frozen=True, slots=True)
class ContractOverride:
    override_id: str
    contract_id: str
    event_type: ContractEventType
    replacement_value: date | UTCTimestamp
    reason: str
    published_at: UTCTimestamp
    recorded_at: UTCTimestamp
    effective_at: UTCTimestamp
    original_value: date | UTCTimestamp | None = None
    occurrence_index: int = 0
    supersedes: tuple[str, ...] = ()
    official: bool = False
    provenance: tuple[object, ...] = ()

    def __post_init__(self):
        _text(self.override_id)
        _text(self.contract_id)
        _text(self.reason)
        object.__setattr__(
            self, "event_type", ContractEventType.from_wire(self.event_type)
        )
        object.__setattr__(self, "replacement_value", temporal(self.replacement_value))
        if self.original_value is not None:
            object.__setattr__(self, "original_value", temporal(self.original_value))
        for name in ("published_at", "recorded_at", "effective_at"):
            object.__setattr__(self, name, instant(getattr(self, name)))
        for name in ("supersedes", "provenance"):
            object.__setattr__(self, name, _freeze(tuple(getattr(self, name))))
        if type(self.occurrence_index) is not int or self.occurrence_index < 0:
            raise LifecycleError("Invalid occurrence index.")
        if len(set(self.supersedes)) != len(self.supersedes):
            raise LifecycleError("Duplicate superseded override.")
        if type(self.official) is not bool:
            raise TypeError("official must be bool.")
        if self.official and not self.provenance:
            raise LifecycleError("Official overrides require provenance.")


@dataclass(frozen=True, slots=True)
class ListingSnapshot:
    contract_id: str
    listing_version: str
    established_at: UTCTimestamp
    events: tuple[ContractEvent, ...]

    def __post_init__(self):
        _text(self.contract_id)
        _text(self.listing_version)
        object.__setattr__(self, "established_at", instant(self.established_at))
        object.__setattr__(self, "events", tuple(self.events))
        if any(
            e.contract_id != self.contract_id or e.value is None for e in self.events
        ):
            raise LifecycleError("Invalid listed event snapshot.")
        keys = [(e.event_type, e.occurrence_index) for e in self.events]
        if len(set(keys)) != len(keys):
            raise LifecycleError("Duplicate listed event.")


@dataclass(frozen=True, slots=True)
class LifecycleWindowRule:
    window_type: LifecycleWindowType
    start: EventReference
    end: EventReference
    include_start: bool = True
    include_end: bool = False
    position_side: PositionSide | None = None

    def __post_init__(self):
        object.__setattr__(
            self, "window_type", LifecycleWindowType.from_wire(self.window_type)
        )
        if type(self.include_start) is not bool or type(self.include_end) is not bool:
            raise TypeError("Window boundaries must be bool.")
        if self.position_side is not None:
            object.__setattr__(
                self, "position_side", PositionSide.from_wire(self.position_side)
            )


@dataclass(frozen=True, slots=True)
class LifecycleWindow:
    window_type: LifecycleWindowType
    start: date | UTCTimestamp
    end: date | UTCTimestamp
    include_start: bool = True
    include_end: bool = False
    position_side: PositionSide | None = None

    def __post_init__(self):
        object.__setattr__(
            self, "window_type", LifecycleWindowType.from_wire(self.window_type)
        )
        for name in ("start", "end"):
            object.__setattr__(self, name, temporal(getattr(self, name)))
        if type(self.start) is not type(self.end) or self.start > self.end:
            raise LifecycleError(
                "Window endpoints must have matching precision and ordered values."
            )
        if type(self.include_start) is not bool or type(self.include_end) is not bool:
            raise TypeError("Window boundaries must be bool.")
        if self.position_side is not None:
            object.__setattr__(
                self, "position_side", PositionSide.from_wire(self.position_side)
            )

    def contains(self, value):
        value = temporal(value)
        if type(value) is not type(self.start):
            raise LifecycleError("Window query requires matching temporal precision.")
        return (value > self.start or self.include_start and value == self.start) and (
            value < self.end or self.include_end and value == self.end
        )


@dataclass(frozen=True, slots=True)
class EventConstraint:
    left: EventReference
    operator: str
    right: EventReference

    def __post_init__(self):
        if self.operator not in ("<", "<=", "==", ">=", ">"):
            raise LifecycleError("Unsupported event constraint.")


@dataclass(frozen=True, slots=True)
class LifecycleDefinition:
    product_id: str
    rule_ids: tuple[str, ...]
    version: str = "1"
    settlement_method: SettlementMethod = SettlementMethod.UNKNOWN
    windows: tuple[LifecycleWindowRule, ...] = ()
    constraints: tuple[EventConstraint, ...] = ()
    exercise_style: str | None = None
    observation_style: str | None = None
    effective_from: date = date.min
    effective_to: date | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    provenance: tuple[object, ...] = ()

    def __post_init__(self):
        _text(self.product_id)
        _text(self.version)
        for name in ("rule_ids", "windows", "constraints"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if len(set(self.rule_ids)) != len(self.rule_ids):
            raise LifecycleError("Duplicate lifecycle rule.")
        object.__setattr__(
            self,
            "settlement_method",
            SettlementMethod.from_wire(self.settlement_method),
        )
        for name in ("published_at", "recorded_at"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        if (
            type(self.effective_from) is not date
            or self.effective_to is not None
            and (
                type(self.effective_to) is not date
                or self.effective_to <= self.effective_from
            )
        ):
            raise LifecycleError("Invalid lifecycle definition effective range.")
        object.__setattr__(self, "provenance", _freeze(self.provenance))


@dataclass(frozen=True, slots=True)
class ContractLifecycle:
    contract: ContractReference
    definition_version: str
    events: tuple[ContractEvent, ...]
    windows: tuple[LifecycleWindow, ...]
    settlement_method: SettlementMethod
    as_of: UTCTimestamp | None
    recorded_as_of: UTCTimestamp | None
    registry_hash: str
    completeness: LifecycleCompleteness
    applied_overrides: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    verification_status: str = "unverified"
    definition: LifecycleDefinition | None = None
    override_records: tuple[ContractOverride, ...] = ()
    content_hash: str = field(init=False)

    def __post_init__(self):
        for name in (
            "events",
            "windows",
            "applied_overrides",
            "warnings",
            "override_records",
        ):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name, enum in (
            ("settlement_method", SettlementMethod),
            ("completeness", LifecycleCompleteness),
        ):
            object.__setattr__(self, name, enum.from_wire(getattr(self, name)))
        for name in ("as_of", "recorded_as_of"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        if any(e.contract_id != self.contract.contract_id for e in self.events):
            raise LifecycleError("Lifecycle contains another contract’s events.")
        object.__setattr__(self, "content_hash", content_hash(self))


@dataclass(frozen=True, slots=True)
class LifecycleContext:
    calendars: Mapping[str, object] = field(default_factory=dict)
    anchors: Mapping[str, object] = field(default_factory=dict)
    external_events: tuple[ExternalEventRecord, ...] = ()
    cutoff_values: Mapping[str, ExternalEventRecord] = field(default_factory=dict)
    rule_context: object | None = None
    # Trusted application predicate; never loaded from configuration/persistence.
    listed_event_is_valid: object | None = None
    amendment_selector: object | None = None
    applicability: Mapping[str, EventApplicability] = field(default_factory=dict)

    def __post_init__(self):
        for name in ("calendars", "anchors", "cutoff_values"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))
        object.__setattr__(self, "external_events", tuple(self.external_events))
        object.__setattr__(
            self,
            "applicability",
            MappingProxyType(
                {
                    key: EventApplicability.from_wire(value)
                    for key, value in self.applicability.items()
                }
            ),
        )
        if any(not isinstance(v, ExternalEventRecord) for v in self.external_events):
            raise TypeError("External inputs require timestamped records.")
        if any(
            not isinstance(v, ExternalEventRecord) for v in self.cutoff_values.values()
        ):
            raise TypeError("Cutoff inputs require timestamped records.")
