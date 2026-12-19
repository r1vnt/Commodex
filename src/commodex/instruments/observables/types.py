"""Immutable definitions, dated Base requirements and externally supplied records.

Base ObservationReference.observation_id identifies an observable. The record ID
on Observation identifies one supplied value, including one particular revision.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import InitVar, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import TypeVar

from ...core.calendar.lifecycle.types import EventReference
from ...core.calendar.types import DateRange, TimeInterval, UTCTimestamp
from ...core.conventions.types import EffectivePeriod
from ...core.units.types import PhysicalQuantity
from ..base.context import InstrumentObservationContext
from ..base.references import GradeReference, LocationReference
from ..base.types import (
    CalendarReference,
    InstrumentReference,
    ObservationReference,
    ObservationRequirement as BaseObservationRequirement,
)
from ..lifecycle.types import LifecycleEventId
from ..specifications.identifiers import CommodityId, _Identifier, _text
from .enums import (
    AggregationMethod,
    AlignmentPolicy,
    MissingObservationPolicy,
    ObservableType,
    ObservationAvailability,
    ObservationFrequency,
    ObservationOrigin,
    ObservationPerspective,
    ObservationPrecision,
    ObservationQualityStatus,
    ObservationStatus,
    ObservationValueType,
    RevisionPolicy,
    SamplingMethod,
)

__all__ = (
    "ObservableId", "ObservationId", "ObservableType", "ObservationValueType",
    "ObservationAvailability", "ObservationOrigin", "ObservationPerspective",
    "ObservationPrecision", "ObservationQualityStatus", "RevisionPolicy",
    "SamplingMethod", "AlignmentPolicy", "MissingObservationPolicy", "AggregationMethod",
    "ObservationFrequency", "ObservationStatus", "ObservableReference",
    "ObservationReference", "BaseObservationRequirement", "CommodityReference",
    "InstrumentReference", "LocationReference", "GradeReference", "CalendarReference",
    "ObservationProvenance", "ObservationMetadata", "ObservableMetadata",
    "ObservationQuality", "ObservationDependency", "ObservableDefinition",
    "ObservationWindow", "ObservationKey", "ObservationSchedule", "ObservationRequirement",
    "ObservationValue", "Observation", "ObservationSeries", "ObservationContext",
    "ObservationResult", "ObservationRevision", "ObservationFingerprint",
    "ObservationSnapshot", "ObservationCoverage", "ObservationBatch",
)


class ObservableId(_Identifier):
    """Canonical identity of reusable information."""

    __slots__ = ()


class ObservationId(_Identifier):
    """Identity of an individual supplied record."""

    __slots__ = ()


_T = TypeVar("_T")


def _require(value: object, expected: type[_T], name: str) -> _T:
    if not isinstance(value, expected):
        raise TypeError(f"{name} must be a {expected.__name__}")
    return value


def _items(values, expected: type[_T]) -> tuple[_T, ...]:
    if isinstance(values, (str, bytes, Mapping, set, frozenset)):
        raise TypeError("Expected an ordered collection")
    return tuple(_require(v, expected, "item") for v in values)


def _strings(values) -> tuple[str, ...]:
    return tuple(_text(v, "item") for v in _items(values, str))


def _optional_text(record, *names):
    for name in names:
        if (value := getattr(record, name)) is not None:
            object.__setattr__(record, name, _text(value, name))


def _capture_zones(record, *names):
    """Retain source zone names or fixed offsets alongside UTC instants."""
    zones = dict(record.source_timezones)
    if zones.keys() - set(names):
        raise ValueError("Unexpected source timezone field")
    for name in names:
        stamp = getattr(record, name)
        if not isinstance(stamp, datetime):
            zones.pop(name, None)
        elif stamp.tzinfo is not None:
            zone = getattr(stamp.tzinfo, "key", None) or str(stamp.tzinfo)
            if zone != "UTC":
                zones[name] = zone
    object.__setattr__(record, "source_timezones", _named(zones, lambda v: _text(v, "timezone")))


def _timestamps(record, *names):
    for name in names:
        if (value := getattr(record, name)) is not None:
            object.__setattr__(record, name, UTCTimestamp(value).value)


def _decimal(value: Decimal) -> Decimal:
    if not _require(value, Decimal, "value").is_finite():
        raise ValueError("Observation values must be finite")
    return value


def _named(values, convert):
    """Detach caller mappings and reject collisions after trimming field names."""
    result = {}
    for name, value in _require(values, Mapping, "fields").items():
        name = _text(name, "field name")
        if name in result:
            raise ValueError(f"Duplicate field {name!r}")
        result[name] = convert(value)
    return MappingProxyType(dict(sorted(result.items())))


class ObservableReference(ObservationReference):
    """Base-compatible reference accepting the observable_id spelling."""

    __slots__ = ()

    def __init__(self, *, observable_id: ObservableId | str | None = None,
                 observation_id: str | None = None, **fields):
        if observable_id is not None and observation_id is not None and observable_id != observation_id:
            raise ValueError("Conflicting observable IDs")
        identity = observable_id if observable_id is not None else observation_id
        if identity is None:
            raise ValueError("An observable ID is required")
        super().__init__(observation_id=ObservableId(identity), **fields)

    @property
    def observable_id(self) -> ObservableId:
        return ObservableId(self.observation_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommodityReference:
    commodity_id: CommodityId
    version: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        _optional_text(self, "version")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationProvenance:
    source_id: str
    provider_id: str | None = None
    provider_version: str | None = None
    source_record_id: str | None = None
    documentation_reference: str | None = None
    verification_status: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        _optional_text(self, "provider_id", "provider_version", "source_record_id",
                       "documentation_reference", "verification_status")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationMetadata:
    description: str = ""
    tags: tuple[str, ...] = ()
    provenance: ObservationProvenance | None = None

    def __post_init__(self):
        _require(self.description, str, "description")
        object.__setattr__(self, "tags", _strings(self.tags))
        if self.provenance is not None:
            _require(self.provenance, ObservationProvenance, "provenance")


ObservableMetadata = ObservationMetadata


@dataclass(frozen=True, slots=True, kw_only=True, init=False)
class ObservationQuality:
    """Preserve the distinction between suspect data and data awaiting assessment."""

    status: ObservationQualityStatus
    flags: tuple[str, ...]
    diagnostics: tuple[str, ...]

    def __init__(
        self, *, status: ObservationQualityStatus | None = None,
        is_valid: bool | None = None, flags: tuple[str, ...] = (),
        diagnostics: tuple[str, ...] = (),
    ):
        if is_valid is not None:
            _require(is_valid, bool, "is_valid")
            legacy = ObservationQualityStatus.VALID if is_valid else ObservationQualityStatus.INVALID
            if status is not None and status != legacy:
                raise ValueError("Conflicting quality status and is_valid")
            status = legacy
        if status is None:
            status = ObservationQualityStatus.UNKNOWN
        object.__setattr__(self, "status", ObservationQualityStatus(status))
        object.__setattr__(self, "flags", _strings(flags))
        object.__setattr__(self, "diagnostics", _strings(diagnostics))

    @property
    def is_valid(self) -> bool | None:
        if self.status is ObservationQualityStatus.VALID:
            return True
        if self.status is ObservationQualityStatus.INVALID:
            return False
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationDependency:
    observable_reference: ObservationReference
    role: str
    required: bool = True

    def __post_init__(self):
        _require(self.observable_reference, ObservationReference, "observable_reference")
        object.__setattr__(self, "role", _text(self.role, "role"))
        _require(self.required, bool, "required")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservableDefinition:
    """Reusable specification without realised values or provider connections."""

    observable_id: ObservableId
    observable_type: ObservableType
    value_type: ObservationValueType
    name: str
    unit: str | None = None
    currency: str | None = None
    commodity_reference: CommodityReference | None = None
    instrument_reference: InstrumentReference | None = None
    location_reference: LocationReference | None = None
    grade_reference: GradeReference | None = None
    observation_frequency: ObservationFrequency | None = None
    calendar_reference: CalendarReference | None = None
    methodology_reference: str | None = None
    metadata: ObservableMetadata | None = None
    version: str | None = None
    effective_period: EffectivePeriod | None = None
    dependencies: tuple[ObservationDependency, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "observable_id", ObservableId(self.observable_id))
        object.__setattr__(self, "observable_type", ObservableType(self.observable_type))
        object.__setattr__(self, "value_type", ObservationValueType(self.value_type))
        object.__setattr__(self, "name", _text(self.name, "name"))
        _optional_text(self, "version", "unit", "currency", "methodology_reference")
        if self.observation_frequency is not None:
            object.__setattr__(self, "observation_frequency", ObservationFrequency(self.observation_frequency))
        for name, cls in (
            ("commodity_reference", CommodityReference), ("instrument_reference", InstrumentReference),
            ("location_reference", LocationReference), ("grade_reference", GradeReference),
            ("calendar_reference", CalendarReference), ("metadata", ObservationMetadata),
            ("effective_period", EffectivePeriod),
        ):
            if (ref := getattr(self, name)) is not None:
                _require(ref, cls, name)
        object.__setattr__(self, "dependencies", _items(self.dependencies, ObservationDependency))

    def reference(self) -> ObservableReference:
        return ObservableReference(
            observable_id=self.observable_id, observation_type=self.observable_type.value,
            unit=self.unit, currency=self.currency, version=self.version,
            calendar_id=self.calendar_reference.calendar_id if self.calendar_reference else None,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationWindow:
    """Non-empty half-open Calendar date range or interval of instants."""

    start: date | datetime
    end: date | datetime
    source_timezones: Mapping[str, str] = field(default_factory=dict, compare=False)

    def __post_init__(self):
        _capture_zones(self, "start", "end")
        if isinstance(self.start, datetime):
            interval = TimeInterval(self.start, _require(self.end, datetime, "end"))
            object.__setattr__(self, "start", interval.start.value)
            object.__setattr__(self, "end", interval.end.value)
        else:
            DateRange(self.start, self.end)
        if self.start == self.end:
            raise ValueError("Observation window cannot be empty")


_INSTANT_PRECISIONS: frozenset[ObservationPrecision] = frozenset(
    {
        ObservationPrecision.SECOND,
        ObservationPrecision.MILLISECOND,
        ObservationPrecision.MICROSECOND,
        ObservationPrecision.NANOSECOND,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationKey:
    """Contractual date, instant or interval plus location, grade or other dimensions."""

    observation_date: date | None = None
    instant: datetime | None = None
    window: ObservationWindow | None = None
    precision: ObservationPrecision | None = None
    dimensions: Mapping[str, str] = field(default_factory=dict)
    source_timezones: Mapping[str, str] = field(default_factory=dict, compare=False)

    def __post_init__(self):
        _capture_zones(self, "instant")
        if sum(v is not None for v in (self.observation_date, self.instant, self.window)) != 1:
            raise ValueError("Specify exactly one observation date, instant or window")
        if self.observation_date is not None and type(self.observation_date) is not date:
            raise TypeError("observation_date must be a date without a time")
        _timestamps(self, "instant")
        if self.window is not None:
            _require(self.window, ObservationWindow, "window")
        if self.precision is None:
            inferred = (
                ObservationPrecision.DATE
                if self.observation_date is not None
                else (
                    ObservationPrecision.INTERVAL
                    if self.window is not None
                    else (
                        ObservationPrecision.MICROSECOND
                        if self.instant is not None and self.instant.microsecond
                        else ObservationPrecision.SECOND
                    )
                )
            )
            object.__setattr__(self, "precision", inferred)
        else:
            prec = ObservationPrecision(self.precision)
            if self.observation_date is not None and prec is not ObservationPrecision.DATE:
                raise ValueError("Date observation keys must use DATE precision")
            if self.window is not None and prec is not ObservationPrecision.INTERVAL:
                raise ValueError("Window observation keys must use INTERVAL precision")
            if self.instant is not None and prec not in _INSTANT_PRECISIONS:
                raise ValueError("Instant observation keys must use SECOND, MILLISECOND, MICROSECOND, or NANOSECOND precision")
            object.__setattr__(self, "precision", prec)
        dimensions = _named(self.dimensions, lambda v: _text(v, "dimension"))
        object.__setattr__(self, "dimensions", dimensions)

    def __hash__(self):
        return hash((self.observation_date, self.instant, self.window, self.precision, tuple(self.dimensions.items())))

    @property
    def start(self) -> date | datetime:
        if self.window is not None:
            return self.window.start
        if self.instant is not None:
            return self.instant
        assert self.observation_date is not None
        return self.observation_date


def _ordered_keys(keys):
    keys = _items(keys, ObservationKey)
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate observation key")
    for previous, current in zip(keys, keys[1:]):
        if type(previous.start) is not type(current.start) or previous.start > current.start:
            raise ValueError("Keys must be chronological and use the same temporal precision")
    return keys


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationSchedule:
    """Expected keys supplied by a schedule generator or contract."""

    keys: tuple[ObservationKey, ...]
    schedule_id: str | None = None
    calendar_reference: CalendarReference | None = None

    def __post_init__(self):
        object.__setattr__(self, "keys", _ordered_keys(self.keys))
        _optional_text(self, "schedule_id")
        if self.calendar_reference is not None:
            _require(self.calendar_reference, CalendarReference, "calendar_reference")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationRequirement:
    """Bind a reusable Base declaration to one particular scheduled occurrence."""

    requirement: BaseObservationRequirement
    observation_key: ObservationKey
    instrument_reference: InstrumentReference | None = None

    def __post_init__(self):
        _require(self.requirement, BaseObservationRequirement, "requirement")
        _require(self.observation_key, ObservationKey, "observation_key")
        if self.instrument_reference is not None:
            _require(self.instrument_reference, InstrumentReference, "instrument_reference")

    @property
    def observable_id(self) -> ObservableId:
        return ObservableId(self.requirement.reference_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationValue:
    """Discriminated payload. Record fields must themselves be tagged values.

    Rates and amounts carry their unit or currency. Composition components
    share the stated basis. No implicit percentage scaling or sum is assumed.
    """

    value_type: ObservationValueType
    value: (Decimal | int | bool | str | PhysicalQuantity | ObservationWindow | DateRange
            | TimeInterval | tuple[Decimal, ...] | Mapping[str, Decimal]
            | Mapping[str, ObservationValue] | ObservationSeries | EventReference | LifecycleEventId)
    unit: str | None = None
    currency: str | None = None
    basis: str | None = None

    def __post_init__(self):
        tag = ObservationValueType(self.value_type)
        object.__setattr__(self, "value_type", tag)
        _optional_text(self, "unit", "currency", "basis")
        data = self.value
        match tag:
            case ObservationValueType.DECIMAL | ObservationValueType.MONETARY_AMOUNT | ObservationValueType.RATE:
                _decimal(data)
                if tag is ObservationValueType.MONETARY_AMOUNT and self.currency is None:
                    raise ValueError("A monetary amount requires a currency")
                if tag is ObservationValueType.RATE and self.unit is None:
                    raise ValueError("A rate requires a unit")
            case ObservationValueType.INTEGER:
                if type(data) is not int:
                    raise TypeError("Expected an integer")
            case ObservationValueType.BOOLEAN:
                _require(data, bool, "value")
            case ObservationValueType.CATEGORY:
                data = _text(data, "category")
            case ObservationValueType.QUANTITY:
                _require(data, PhysicalQuantity, "value")
                if self.unit is not None:
                    raise ValueError("The physical quantity already carries its unit")
            case ObservationValueType.INTERVAL:
                if not isinstance(data, (ObservationWindow, DateRange, TimeInterval)):
                    raise TypeError("Expected an observation or Calendar interval")
            case ObservationValueType.RANGE | ObservationValueType.VECTOR:
                data = tuple(_decimal(v) for v in _items(data, Decimal))
                if not data:
                    raise ValueError("Empty vector or range")
                if tag is ObservationValueType.RANGE and (len(data) != 2 or data[0] > data[1]):
                    raise ValueError("Expected an ordered lower and upper bound")
            case ObservationValueType.COMPOSITION:
                data = _named(data, _decimal)
                if not data or any(v < 0 for v in data.values()):
                    raise ValueError("Expected non-negative composition components")
            case ObservationValueType.RECORD:
                data = _named(data, lambda v: _require(v, ObservationValue, "record field"))
                if not data:
                    raise ValueError("A structured record requires fields")
            case ObservationValueType.TIME_SERIES:
                _require(data, ObservationSeries, "value")
            case ObservationValueType.EVENT_REFERENCE:
                if not isinstance(data, (EventReference, LifecycleEventId)):
                    raise TypeError("Expected a Calendar event reference or Lifecycle event ID")
        object.__setattr__(self, "value", data)


@dataclass(frozen=True, slots=True, kw_only=True)
class Observation:
    """One record with independent publication, access, origin, quality, and temporal dimensions."""

    observation_id: ObservationId
    observable_reference: ObservationReference
    observation_key: ObservationKey
    value: ObservationValue | None
    status: ObservationStatus | None = None
    availability: ObservationAvailability = ObservationAvailability.AVAILABLE
    origin: ObservationOrigin | None = None
    perspective: ObservationPerspective | None = None
    observed_at: datetime | None = None
    calculated_at: datetime | None = None
    published_at: datetime | None = None
    available_at: datetime | None = None
    received_at: datetime | None = None
    recorded_at: datetime | None = None
    revised_at: datetime | None = None
    effective_from: date | datetime | None = None
    effective_to: date | datetime | None = None
    revision_id: str | None = None
    supersedes_id: ObservationId | None = None
    quality: ObservationQuality | None = None
    provenance: ObservationProvenance | None = None
    metadata: ObservationMetadata | None = None
    methodology_reference: str | None = None
    source_timezones: Mapping[str, str] = field(default_factory=dict, compare=False)

    def __post_init__(self):
        _capture_zones(self, "observed_at", "calculated_at", "published_at", "available_at",
                       "received_at", "recorded_at", "revised_at", "effective_from", "effective_to")
        object.__setattr__(self, "observation_id", ObservationId(self.observation_id))
        _require(self.observable_reference, ObservationReference, "observable_reference")
        _require(self.observation_key, ObservationKey, "observation_key")
        availability = ObservationAvailability(self.availability)
        status = self.status
        # Earlier records used the benchmark status to signal a missing value.
        if status == "missing":
            if availability not in (ObservationAvailability.AVAILABLE, ObservationAvailability.MISSING):
                raise ValueError("Conflicting legacy missing status and availability")
            availability = ObservationAvailability.MISSING
            status = None
        object.__setattr__(self, "status", ObservationStatus(status) if status is not None else None)
        object.__setattr__(self, "availability", availability)
        if self.origin is not None:
            object.__setattr__(self, "origin", ObservationOrigin(self.origin))
        if self.perspective is not None:
            object.__setattr__(self, "perspective", ObservationPerspective(self.perspective))
        if availability is ObservationAvailability.AVAILABLE:
            if self.value is None:
                raise ValueError("An available observation requires a value")
            _require(self.value, ObservationValue, "value")
        elif self.value is not None:
            raise ValueError("Only available observations can supply a value")
        _timestamps(
            self,
            "observed_at",
            "calculated_at",
            "published_at",
            "available_at",
            "received_at",
            "recorded_at",
            "revised_at",
        )
        for attr in ("effective_from", "effective_to"):
            val = getattr(self, attr)
            if val is not None:
                if isinstance(val, datetime):
                    object.__setattr__(self, attr, UTCTimestamp(val).value)
                elif type(val) is not date:
                    raise TypeError(f"{attr} must be an exact date, timezone-aware datetime, or None")
        if self.effective_from is not None and self.effective_to is not None:
            if type(self.effective_from) is not type(self.effective_to):
                raise TypeError("effective_from and effective_to must use the same temporal type (date or datetime)")
            if self.effective_from > self.effective_to:
                raise ValueError("effective_from cannot exceed effective_to")
        _optional_text(self, "revision_id", "methodology_reference")
        if self.supersedes_id is not None:
            object.__setattr__(self, "supersedes_id", ObservationId(self.supersedes_id))
            if self.supersedes_id == self.observation_id:
                raise ValueError("An observation cannot supersede itself")
        for name, cls in (("quality", ObservationQuality), ("provenance", ObservationProvenance),
                          ("metadata", ObservationMetadata)):
            if (item := getattr(self, name)) is not None:
                _require(item, cls, name)

    @property
    def observable_id(self) -> ObservableId:
        return ObservableId(self.observable_reference.observation_id)

    @property
    def reference_date(self) -> date | None:
        return self.observation_key.observation_date

    @property
    def observation_interval(self) -> ObservationWindow | None:
        return self.observation_key.window


def _records(values):
    records = _items(values, Observation)
    if len({v.observation_id for v in records}) != len(records):
        raise ValueError("Duplicate observation record ID")
    return records


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationSeries:
    """One selected record per key, in chronological order."""

    observable_reference: ObservationReference
    observations: tuple[Observation, ...]

    def __post_init__(self):
        ref = _require(self.observable_reference, ObservationReference, "observable_reference")
        records = _records(self.observations)
        _ordered_keys(v.observation_key for v in records)
        if any(v.observable_reference.to_dict() != ref.to_dict() for v in records):
            raise ValueError("Series members must share the same observable reference")
        object.__setattr__(self, "observations", records)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationContext:
    """Explicit knowledge cutoff and optional effective date/policies for resolution."""

    as_of: datetime | None = None
    effective_date: date | None = None
    provider_id: str | None = None
    snapshot_id: str | None = None
    pinned_versions: Mapping[str, str] = field(default_factory=dict)
    revision_policy: RevisionPolicy | None = None
    alignment_policy: AlignmentPolicy | None = None
    missing_observation_policy: MissingObservationPolicy | None = None
    sampling_method: SamplingMethod | None = None
    aggregation_method: AggregationMethod | None = None
    perspective: ObservationPerspective | None = None
    include_preliminary: bool = False
    include_corrected: bool = True
    knowledge_time: InitVar[datetime | None] = None

    def __post_init__(self, knowledge_time):
        if knowledge_time is not None:
            cutoff = UTCTimestamp(knowledge_time).value
            if self.as_of is not None and UTCTimestamp(self.as_of).value != cutoff:
                raise ValueError("Conflicting as_of and knowledge_time cutoffs")
            object.__setattr__(self, "as_of", cutoff)
        _timestamps(self, "as_of")
        for attr, enum_cls in (
            ("revision_policy", RevisionPolicy),
            ("alignment_policy", AlignmentPolicy),
            ("missing_observation_policy", MissingObservationPolicy),
            ("sampling_method", SamplingMethod),
            ("aggregation_method", AggregationMethod),
            ("perspective", ObservationPerspective),
        ):
            if (val := getattr(self, attr)) is not None:
                object.__setattr__(self, attr, enum_cls(val))
        _optional_text(self, "provider_id", "snapshot_id")
        _require(self.include_preliminary, bool, "include_preliminary")
        _require(self.include_corrected, bool, "include_corrected")
        if self.effective_date is not None and type(self.effective_date) is not date:
            raise TypeError("effective_date must be a date without a time")
        pins = _named(self.pinned_versions, lambda v: _text(v, "version"))
        object.__setattr__(self, "pinned_versions", pins)

    @classmethod
    def from_base(cls, context: InstrumentObservationContext) -> ObservationContext:
        """Copy the temporal and revision policy without retaining external providers."""
        return cls(
            as_of=context.as_of.value if context.as_of is not None else None,
            effective_date=context.effective_date,
            pinned_versions=context.pinned_versions,
            include_preliminary=context.include_preliminary,
            include_corrected=context.include_corrected,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationResult:
    requirement: ObservationRequirement
    observation: Observation | None = None
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self):
        req = _require(self.requirement, ObservationRequirement, "requirement")
        object.__setattr__(self, "diagnostics", _strings(self.diagnostics))
        if self.observation is not None:
            record = _require(self.observation, Observation, "observation")
            if (record.observable_id, record.observation_key) != (req.observable_id, req.observation_key):
                raise ValueError("Observation does not match requested observable and key")
            ref = req.requirement.observation_reference
            if ref and ref.version is not None and ref.version != record.observable_reference.version:
                raise ValueError("Observation does not match pinned version")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationRevision:
    revision_id: str
    observation_id: ObservationId
    supersedes_id: ObservationId
    recorded_at: datetime
    reason: str | None = None
    source_timezones: Mapping[str, str] = field(default_factory=dict, compare=False)

    def __post_init__(self):
        _capture_zones(self, "recorded_at")
        object.__setattr__(self, "revision_id", _text(self.revision_id, "revision_id"))
        object.__setattr__(self, "observation_id", ObservationId(self.observation_id))
        object.__setattr__(self, "supersedes_id", ObservationId(self.supersedes_id))
        if self.observation_id == self.supersedes_id:
            raise ValueError("A revision must identify two different records")
        object.__setattr__(self, "recorded_at", UTCTimestamp(self.recorded_at).value)
        _optional_text(self, "reason")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationFingerprint:
    """Externally computed digest with explicit algorithm and canonicalisation version."""

    digest: str
    algorithm: str = "sha256"
    canonicalisation_version: str = "1"

    def __post_init__(self):
        for name in ("digest", "algorithm", "canonicalisation_version"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.algorithm.lower() == "sha256":
            if len(self.digest) != 64 or any(c not in "0123456789abcdefABCDEF" for c in self.digest):
                raise ValueError("Expected a 64-character hexadecimal SHA-256 digest")
            object.__setattr__(self, "digest", self.digest.lower())


class _SnapshotIndex:
    # Rebuild the lookup on construction. Keep it out of persisted fields and hashes.
    __slots__ = ("_by_key",)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationSnapshot(_SnapshotIndex):
    snapshot_id: str
    as_of: datetime
    observations: tuple[Observation, ...]
    definitions: tuple[ObservableDefinition, ...] = ()
    fingerprint: ObservationFingerprint | None = None
    source_timezones: Mapping[str, str] = field(default_factory=dict, compare=False)

    @classmethod
    def from_resolutions(cls, results, *, knowledge_time, definitions=(), snapshot_id=None):
        """Capture resolved records at an explicit cutoff, rejecting gaps and look-ahead."""
        from dataclasses import replace
        from .exceptions import ObservationSnapshotError
        from .fingerprinting import fingerprint_snapshot
        from .resolution import _known

        cutoff = UTCTimestamp(knowledge_time).value
        records = {}
        for result in results:
            record = result.observation
            if record is None:
                raise ObservationSnapshotError("Unresolved requirement", requirement_id=result.requirement_id)
            known = _known(record)
            if known is None or known > cutoff or (result.knowledge_time and result.knowledge_time > cutoff):
                raise ObservationSnapshotError("Cannot establish eligibility at snapshot cutoff")
            previous = records.setdefault(record.observation_id, record)
            if previous != record:
                raise ObservationSnapshotError("Conflicting records share an observation ID")
        snapshot = cls(snapshot_id=snapshot_id or "content", as_of=knowledge_time,
                       observations=tuple(records.values()), definitions=tuple(definitions))
        if snapshot_id is None:
            snapshot = replace(snapshot, snapshot_id=fingerprint_snapshot(snapshot).digest)
        return replace(snapshot, fingerprint=fingerprint_snapshot(snapshot))

    def __post_init__(self):
        _capture_zones(self, "as_of")
        object.__setattr__(self, "snapshot_id", _text(self.snapshot_id, "snapshot_id"))
        object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        records = _records(self.observations)
        for record in records:
            known = record.available_at or record.published_at
            if any(t is not None and t > self.as_of for t in (known, record.recorded_at)):
                raise ValueError("Observation was unavailable at the snapshot cutoff")
        object.__setattr__(self, "observations", records)
        index = {}
        for record in records:
            index.setdefault(record.observation_key, []).append(record)
        object.__setattr__(self, "_by_key", MappingProxyType({k: tuple(v) for k, v in index.items()}))
        object.__setattr__(self, "definitions", _items(self.definitions, ObservableDefinition))
        if self.fingerprint is not None:
            _require(self.fingerprint, ObservationFingerprint, "fingerprint")

    def observations_at(self, key: ObservationKey) -> tuple[Observation, ...]:
        """All sources and revisions for one occurrence in original order."""
        return self._by_key.get(key, ())


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationCoverage:
    observable_reference: ObservationReference
    required: tuple[ObservationKey, ...]
    available: tuple[ObservationKey, ...]

    def __post_init__(self):
        _require(self.observable_reference, ObservationReference, "observable_reference")
        object.__setattr__(self, "required", _ordered_keys(self.required))
        object.__setattr__(self, "available", _ordered_keys(self.available))

    @property
    def missing(self) -> tuple[ObservationKey, ...]:
        present = set(self.available)
        return tuple(key for key in self.required if key not in present)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationBatch:
    requirements: tuple[ObservationRequirement, ...] = ()
    results: tuple[ObservationResult, ...] = ()
    context: ObservationContext | None = None

    def __post_init__(self):
        object.__setattr__(self, "requirements", _items(self.requirements, ObservationRequirement))
        object.__setattr__(self, "results", _items(self.results, ObservationResult))
        if self.context is not None:
            _require(self.context, ObservationContext, "context")
        requested = set(self.requirements)
        if requested and any(r.requirement not in requested for r in self.results):
            raise ValueError("Batch includes a result for an unrequested requirement")
