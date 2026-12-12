"""Immutable market records; identity discovery never implies schedule coverage."""

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from datetime import date, timedelta
from types import MappingProxyType

from ..enums import CalendarStatus, VerificationStatus
from ..timezones import get_timezone
from ..types import CalendarProvenance, TimeInterval, UTCTimestamp
from .classifications import (
    ActivityType,
    AuctionEventType,
    CoverageState,
    MarketRelationship,
    MarketSessionState,
    MarketType,
    SessionState,
    TimeBasis,
)
from .identifiers import validate_identifier, validate_mic


def stamp(value):
    return (
        None
        if value is None
        else value
        if isinstance(value, UTCTimestamp)
        else UTCTimestamp(value)
    )


def text(value):
    if type(value) is not str or not value.strip():
        raise ValueError("Expected a nonempty string.")
    return value


def civil(value):
    if type(value) is not date:
        raise TypeError("Expected an exact Gregorian date.")
    return value


@dataclass(frozen=True, slots=True)
class ReferenceMetadata:
    source_id: str
    source_url: str | None = None
    source_document_version: str | None = None
    source_content_hash: str | None = None
    published_at: UTCTimestamp | None = None
    retrieved_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    effective_from: date = date.min
    effective_to: date | None = None
    superseded_at: UTCTimestamp | None = None
    calendar_version: str = "1"
    schema_version: str = "1.0"
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    coverage_start: date | None = None
    coverage_end: date | None = None
    projection_status: CalendarStatus = CalendarStatus.PROJECTED

    def __post_init__(self):
        text(self.source_id)
        text(self.calendar_version)
        for value in (self.source_url, self.source_document_version):
            if value is not None:
                text(value)
        if self.schema_version != "1.0":
            raise ValueError("Unsupported market reference schema.")
        civil(self.effective_from)
        if (
            self.effective_to is not None
            and civil(self.effective_to) <= self.effective_from
        ):
            raise ValueError("Effective range must be nonempty and half-open.")
        for name in ("published_at", "retrieved_at", "recorded_at", "superseded_at"):
            object.__setattr__(self, name, stamp(getattr(self, name)))
        for value in (self.coverage_start, self.coverage_end):
            if value is not None:
                civil(value)
        if (
            (self.coverage_start is None) != (self.coverage_end is None)
            or self.coverage_start is not None
            and self.coverage_start >= self.coverage_end
        ):
            raise ValueError(
                "Coverage requires both ordered half-open bounds, or neither."
            )
        object.__setattr__(
            self,
            "verification_status",
            VerificationStatus.from_wire(self.verification_status),
        )
        object.__setattr__(
            self, "projection_status", CalendarStatus.from_wire(self.projection_status)
        )
        if self.source_content_hash is not None and (
            type(self.source_content_hash) is not str
            or len(self.source_content_hash) != 64
            or any(char not in "0123456789abcdef" for char in self.source_content_hash)
        ):
            raise ValueError("Source content checksum must be SHA-256.")


@dataclass(frozen=True, slots=True)
class MarketDefinition:
    market_id: str
    name: str
    market_type: MarketType
    metadata: ReferenceMetadata
    region: str = "unspecified"
    priority: int = 3
    commodity_families: tuple[str, ...] = ()
    exchange_group_id: str | None = None
    exchange_id: str | None = None
    venue_id: str | None = None
    operating_mic: str | None = None
    segment_mic: str | None = None
    roles: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    coverage: Mapping[str, CoverageState] = field(default_factory=dict)

    def __post_init__(self):
        validate_identifier(self.market_id)
        text(self.name)
        text(self.region)
        if not isinstance(self.metadata, ReferenceMetadata):
            raise TypeError("Market definitions require reference metadata.")
        object.__setattr__(self, "market_type", MarketType.from_wire(self.market_type))
        if type(self.priority) is not int or self.priority not in (1, 2, 3):
            raise ValueError("Discovery priority must be 1, 2 or 3.")
        for name in ("exchange_group_id", "exchange_id", "venue_id"):
            if getattr(self, name) is not None:
                validate_identifier(getattr(self, name))
        for value in (self.operating_mic, self.segment_mic):
            if value is not None:
                validate_mic(value)
        for name in ("commodity_families", "roles", "aliases"):
            values = tuple(getattr(self, name))
            for value in values:
                text(value)
            object.__setattr__(self, name, values)
        if not isinstance(self.coverage, Mapping):
            raise TypeError("Market coverage must be an activity/status mapping.")
        object.__setattr__(
            self,
            "coverage",
            MappingProxyType(
                {
                    text(key): CoverageState.from_wire(value)
                    for key, value in self.coverage.items()
                }
            ),
        )


@dataclass(frozen=True, slots=True)
class ProductDefinition:
    product_id: str
    native_code: str
    market_id: str
    exchange_id: str
    venue_id: str
    metadata: ReferenceMetadata
    product_group_id: str | None = None
    commodity_id: str | None = None
    inherit_calendar_from: tuple[str, str] | None = None
    exchange_group_id: str | None = None
    market_segment_id: str | None = None

    def __post_init__(self):
        for value in (self.product_id, self.market_id, self.exchange_id, self.venue_id):
            validate_identifier(value)
        text(self.native_code)
        if not isinstance(self.metadata, ReferenceMetadata):
            raise TypeError("Products require reference metadata.")
        for value in (
            self.product_group_id,
            self.commodity_id,
            self.exchange_group_id,
            self.market_segment_id,
        ):
            if value is not None:
                validate_identifier(value)
        if self.inherit_calendar_from is not None:
            selector = tuple(self.inherit_calendar_from)
            if len(selector) != 2 or selector[0] not in {
                "product_group",
                "venue",
                "exchange",
                "exchange_group",
                "market_segment",
            }:
                raise ValueError("Inheritance must name an explicit hierarchy target.")
            validate_identifier(selector[1])
            object.__setattr__(self, "inherit_calendar_from", selector)


@dataclass(frozen=True, slots=True)
class CalendarAssignment:
    assignment_id: str
    target_type: str
    target_id: str
    calendar_id: str | None
    metadata: ReferenceMetadata
    activity: str = "trading"
    overrides: tuple = ()
    authorize_reopening: bool = False
    priority: int = 0
    permission_overrides: Mapping = field(default_factory=dict)
    relative_template_ids: tuple[str, ...] = ()

    def __post_init__(self):
        validate_identifier(self.assignment_id)
        validate_identifier(self.target_id)
        if self.target_type not in {
            "exchange_group",
            "exchange",
            "venue",
            "market_segment",
            "product_group",
            "product",
            "contract",
            "market",
            "benchmark",
            "registry",
        }:
            raise ValueError("Unknown assignment scope.")
        if self.calendar_id is not None:
            validate_identifier(self.calendar_id)
        if not isinstance(self.metadata, ReferenceMetadata):
            raise TypeError("Calendar assignments require reference metadata.")
        text(self.activity)
        if type(self.authorize_reopening) is not bool or type(self.priority) is not int:
            raise TypeError("Invalid override precedence/authorisation.")
        from ..sessions import SessionOverride

        values = tuple(self.overrides)
        if any(not isinstance(item, SessionOverride) for item in values):
            raise TypeError("Assignments require explicit SessionOverride records.")
        object.__setattr__(self, "overrides", values)
        permissions = dict(self.permission_overrides)
        if any(
            type(key) is not str or not key or not isinstance(value, TradingPermissions)
            for key, value in permissions.items()
        ):
            raise TypeError(
                "Permission overrides map explicit segment IDs to complete TradingPermissions records."
            )
        object.__setattr__(self, "permission_overrides", MappingProxyType(permissions))
        identifiers = tuple(self.relative_template_ids)
        for identifier in identifiers:
            validate_identifier(identifier)
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("Relative session template IDs must be unique.")
        object.__setattr__(self, "relative_template_ids", identifiers)


@dataclass(frozen=True, slots=True)
class CommodityMarketMapping:
    mapping_id: str
    commodity_id: str
    commodity_family: str
    market_id: str | None
    relationship: MarketRelationship
    market_type: MarketType | None
    provenance: CalendarProvenance
    assay_references: tuple[str, ...] = ()
    supported_quote_units: tuple[str, ...] = ()
    exchange_id: str | None = None
    venue_id: str | None = None
    product_id: str | None = None
    trading_calendar_id: str | None = None
    pricing_calendar_id: str | None = None
    clearing_calendar_id: str | None = None
    delivery_calendar_id: str | None = None
    effective_from: date = date.min
    effective_to: date | None = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    metadata: ReferenceMetadata | None = None

    def __post_init__(self):
        for value in (self.mapping_id, self.commodity_id):
            validate_identifier(value)
        text(self.commodity_family)
        civil(self.effective_from)
        if (
            self.effective_to is not None
            and civil(self.effective_to) <= self.effective_from
        ):
            raise ValueError("Invalid mapping validity period.")
        object.__setattr__(
            self, "relationship", MarketRelationship.from_wire(self.relationship)
        )
        if self.market_type is not None:
            object.__setattr__(
                self, "market_type", MarketType.from_wire(self.market_type)
            )
        object.__setattr__(
            self,
            "verification_status",
            VerificationStatus.from_wire(self.verification_status),
        )
        if not isinstance(self.provenance, CalendarProvenance):
            raise TypeError("Commodity mappings require provenance.")
        if self.metadata is None:
            object.__setattr__(
                self,
                "metadata",
                ReferenceMetadata(
                    self.provenance.source_id or "USER.COMMODITY_MAPPING",
                    source_url=self.provenance.source_url,
                    source_document_version=self.provenance.document_version
                    or self.provenance.source_version,
                    source_content_hash=self.provenance.content_hash
                    or self.provenance.checksum,
                    published_at=self.provenance.published_at,
                    effective_from=self.effective_from,
                    effective_to=self.effective_to,
                    verification_status=self.verification_status,
                    projection_status=self.provenance.status,
                ),
            )
        elif not isinstance(self.metadata, ReferenceMetadata):
            raise TypeError("Mapping metadata must be ReferenceMetadata.")
        for name in (
            "market_id",
            "exchange_id",
            "venue_id",
            "product_id",
            "trading_calendar_id",
            "pricing_calendar_id",
            "clearing_calendar_id",
            "delivery_calendar_id",
        ):
            if getattr(self, name) is not None:
                validate_identifier(getattr(self, name))
        for name in ("assay_references", "supported_quote_units"):
            values = tuple(getattr(self, name))
            [text(value) for value in values]
            object.__setattr__(self, name, values)
        if self.relationship == MarketRelationship.NOT_INDEPENDENTLY_TRADABLE and any(
            (self.market_id, self.product_id, self.trading_calendar_id)
        ):
            raise ValueError(
                "Units/properties classified as non-tradable cannot acquire invented product or trading mappings."
            )


@dataclass(frozen=True, slots=True)
class TradingPermissions:
    order_entry: bool | None = None
    order_modification: bool | None = None
    order_cancellation: bool | None = None
    order_matching: bool | None = None
    trade_execution: bool | None = None
    auction_participation: bool | None = None
    spread_trading: bool | None = None
    block_trade_reporting: bool | None = None
    tas_trading: bool | None = None
    tam_trading: bool | None = None
    clearing_submission: bool | None = None
    exercise_submission: bool | None = None

    def __post_init__(self):
        if any(
            getattr(self, item.name) is not None
            and type(getattr(self, item.name)) is not bool
            for item in fields(self)
        ):
            raise TypeError(
                "Permissions must be True, False or explicitly unknown (None)."
            )


@dataclass(frozen=True, slots=True)
class ActivityWindow:
    activity_id: str
    activity_type: ActivityType
    start: UTCTimestamp
    end: UTCTimestamp
    venue_id: str
    product_id: str | None
    status: CalendarStatus
    provenance: CalendarProvenance
    metadata: ReferenceMetadata | None = None
    trade_date: date | None = None

    def __post_init__(self):
        text(self.activity_id)
        validate_identifier(self.venue_id)
        if self.product_id is not None:
            validate_identifier(self.product_id)
        object.__setattr__(self, "start", stamp(self.start))
        object.__setattr__(self, "end", stamp(self.end))
        if self.start is None or self.end is None or self.start >= self.end:
            raise ValueError("Activity windows require nonempty absolute intervals.")
        object.__setattr__(
            self, "activity_type", ActivityType.from_wire(self.activity_type)
        )
        object.__setattr__(self, "status", CalendarStatus.from_wire(self.status))
        if not isinstance(self.provenance, CalendarProvenance):
            raise TypeError("Activity windows require provenance.")
        if self.metadata is not None and not isinstance(
            self.metadata, ReferenceMetadata
        ):
            raise TypeError("Invalid activity reference metadata.")
        if self.trade_date is not None:
            civil(self.trade_date)


@dataclass(frozen=True, slots=True)
class SessionEvent:
    event_id: str
    event_type: str
    timestamp: UTCTimestamp
    venue_id: str
    product_id: str | None
    status: CalendarStatus
    provenance: CalendarProvenance
    metadata: ReferenceMetadata | None = None
    trade_date: date | None = None

    def __post_init__(self):
        text(self.event_id)
        text(getattr(self.event_type, "value", self.event_type))
        validate_identifier(self.venue_id)
        object.__setattr__(
            self, "event_type", getattr(self.event_type, "value", self.event_type)
        )
        if self.product_id is not None:
            validate_identifier(self.product_id)
        object.__setattr__(self, "timestamp", stamp(self.timestamp))
        if self.timestamp is None:
            raise ValueError("Session events require an absolute timestamp.")
        object.__setattr__(self, "status", CalendarStatus.from_wire(self.status))
        if not isinstance(self.provenance, CalendarProvenance):
            raise TypeError("Session events require provenance.")
        if self.metadata is not None and not isinstance(
            self.metadata, ReferenceMetadata
        ):
            raise TypeError("Invalid event reference metadata.")
        if self.trade_date is not None:
            civil(self.trade_date)


@dataclass(frozen=True, slots=True)
class SessionInterval:
    interval_id: str
    start: UTCTimestamp
    end: UTCTimestamp
    state: MarketSessionState
    permissions: TradingPermissions
    is_regular: bool
    is_override: bool
    provenance: CalendarProvenance

    def __post_init__(self):
        text(self.interval_id)
        object.__setattr__(self, "start", stamp(self.start))
        object.__setattr__(self, "end", stamp(self.end))
        if self.start is None or self.end is None or self.start >= self.end:
            raise ValueError("Session intervals must be nonempty absolute windows.")
        object.__setattr__(self, "state", MarketSessionState.from_wire(self.state))
        if not isinstance(self.permissions, TradingPermissions) or not isinstance(
            self.provenance, CalendarProvenance
        ):
            raise TypeError("Session intervals require permissions and provenance.")
        if (
            self.state
            in {
                MarketSessionState.CLOSED,
                MarketSessionState.BREAK,
                MarketSessionState.MAINTENANCE,
                MarketSessionState.HALTED,
                MarketSessionState.SUSPENDED,
                MarketSessionState.ORDER_ENTRY_ONLY,
                MarketSessionState.CANCEL_ONLY,
            }
            and self.permissions.trade_execution is True
        ):
            raise ValueError(
                "The declared inactive/entry-only state conflicts with execution permission."
            )
        if type(self.is_regular) is not bool or type(self.is_override) is not bool:
            raise TypeError("Session flags must be bools.")

    def to_time_interval(self):
        return TimeInterval(self.start, self.end)


@dataclass(frozen=True, slots=True)
class TradingSession:
    session_id: str
    calendar_id: str
    exchange_id: str
    venue_id: str
    product_group_id: str | None
    product_id: str | None
    trade_date: date
    timezone: str
    time_basis: TimeBasis
    intervals: tuple[SessionInterval, ...]
    activity_windows: tuple[ActivityWindow, ...]
    events: tuple[SessionEvent, ...]
    interruptions: tuple[TimeInterval, ...]
    applied_overrides: tuple[str, ...]
    calendar_version: str
    is_special_session: bool
    status: CalendarStatus
    published_at: UTCTimestamp | None
    as_of: UTCTimestamp | None
    provenance: tuple[CalendarProvenance, ...]

    def __post_init__(self):
        for value in (
            self.session_id,
            self.calendar_id,
            self.exchange_id,
            self.venue_id,
            self.calendar_version,
        ):
            text(value)
        civil(self.trade_date)
        get_timezone(self.timezone)
        object.__setattr__(self, "time_basis", TimeBasis.from_wire(self.time_basis))
        object.__setattr__(self, "published_at", stamp(self.published_at))
        object.__setattr__(self, "as_of", stamp(self.as_of))
        object.__setattr__(self, "status", CalendarStatus.from_wire(self.status))
        for name, expected in (
            ("intervals", SessionInterval),
            ("activity_windows", ActivityWindow),
            ("events", SessionEvent),
            ("interruptions", TimeInterval),
            ("provenance", CalendarProvenance),
            ("applied_overrides", str),
        ):
            values = tuple(getattr(self, name))
            if any(not isinstance(value, expected) for value in values):
                raise TypeError("Invalid trading-session collection: " + name)
            object.__setattr__(self, name, values)
        if type(self.is_special_session) is not bool:
            raise TypeError("Special-session flag must be bool.")
        if self.as_of is not None:
            publications = (
                self.published_at,
                *(source.published_at for source in self.provenance),
            )
            if any(value is not None and value > self.as_of for value in publications):
                raise ValueError("Session contains information published after as_of.")


@dataclass(frozen=True, slots=True)
class TradingSchedule:
    start: date
    end: date
    sessions: tuple[TradingSession, ...]
    closed_dates: tuple[date, ...]
    as_of: UTCTimestamp | None
    is_projected: bool
    warnings: tuple[str, ...] = ()

    def __post_init__(self):
        civil(self.start)
        civil(self.end)
        if self.start > self.end:
            raise ValueError("Schedule bounds are reversed.")
        object.__setattr__(self, "as_of", stamp(self.as_of))
        for name in ("sessions", "closed_dates", "warnings"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if any(
            not isinstance(item, TradingSession)
            or not self.start <= item.trade_date < self.end
            for item in self.sessions
        ):
            raise ValueError("Schedule session lies outside coverage.")
        if any(item.as_of != self.as_of for item in self.sessions):
            raise ValueError("Schedule/session publication cutoffs must agree.")
        if any(
            type(day) is not date or not self.start <= day < self.end
            for day in self.closed_dates
        ):
            raise ValueError("Closed dates lie outside coverage.")
        if type(self.is_projected) is not bool:
            raise TypeError("Projection flag must be a bool.")


@dataclass(frozen=True, slots=True)
class AssessmentSchedule:
    assessment_id: str
    provider_id: str
    benchmark_id: str
    commodity_id: str
    timezone: str
    assessment_calendar_id: str
    observation_windows: tuple[TimeInterval, ...]
    publication_rule: object
    correction_policy: str | None
    effective_from: date
    effective_to: date | None
    provenance: CalendarProvenance
    metadata: ReferenceMetadata
    publication_dates: tuple[date, ...] = ()
    correction_windows: tuple[TimeInterval, ...] = ()

    def __post_init__(self):
        for value in (
            self.assessment_id,
            self.provider_id,
            self.benchmark_id,
            self.commodity_id,
            self.assessment_calendar_id,
        ):
            validate_identifier(value)
        get_timezone(self.timezone)
        civil(self.effective_from)
        if (
            self.effective_to is not None
            and civil(self.effective_to) <= self.effective_from
        ):
            raise ValueError("Invalid assessment validity range.")
        from ..date_rules import Rule

        if self.publication_rule is not None and not isinstance(
            self.publication_rule, Rule
        ):
            raise TypeError("Publication rule must be a declarative date rule.")
        for name in ("observation_windows", "correction_windows"):
            values = tuple(getattr(self, name))
            if any(not isinstance(value, TimeInterval) for value in values):
                raise TypeError("Assessment windows must be absolute intervals.")
            object.__setattr__(self, name, values)
        dates = tuple(self.publication_dates)
        [civil(day) for day in dates]
        object.__setattr__(self, "publication_dates", dates)
        if not isinstance(self.metadata, ReferenceMetadata) or not isinstance(
            self.provenance, CalendarProvenance
        ):
            raise TypeError("Assessments require reference metadata and provenance.")


@dataclass(frozen=True, slots=True)
class GateClosureRule:
    rule_id: str
    market_id: str
    product_id: str
    market_area: str
    resolution: timedelta
    mechanism: str
    lead_time: timedelta
    metadata: ReferenceMetadata
    gate_opening_lead: timedelta | None = None

    def __post_init__(self):
        for value in (self.rule_id, self.market_id, self.product_id):
            validate_identifier(value)
        text(self.market_area)
        text(self.mechanism)
        if not isinstance(self.resolution, timedelta) or self.resolution <= timedelta():
            raise ValueError("Delivery resolution must be a positive exact duration.")
        if not isinstance(self.lead_time, timedelta) or self.lead_time < timedelta():
            raise ValueError("Gate lead time must be nonnegative.")
        if self.gate_opening_lead is not None and (
            not isinstance(self.gate_opening_lead, timedelta)
            or self.gate_opening_lead < self.lead_time
        ):
            raise ValueError("Gate opening must precede gate closure.")
        if not isinstance(self.metadata, ReferenceMetadata):
            raise TypeError("Gate rules require versioned reference metadata.")


__all__ = (
    "ActivityWindow",
    "AssessmentSchedule",
    "AuctionEventType",
    "CalendarAssignment",
    "CommodityMarketMapping",
    "GateClosureRule",
    "MarketDefinition",
    "ProductDefinition",
    "ReferenceMetadata",
    "SessionEvent",
    "SessionInterval",
    "SessionState",
    "TimeBasis",
    "TradingPermissions",
    "TradingSchedule",
    "TradingSession",
)
