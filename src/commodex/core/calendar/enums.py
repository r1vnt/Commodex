"""Standardised typed enumerations for Commodex calendar conventions and policies.

Every enumeration inherits from :class:`CalendarEnum` and guarantees deterministic,
representation-independent wire serialisation via :meth:`CalendarEnum.to_wire` and
:meth:`CalendarEnum.from_wire`.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Self

_SEPARATOR_RE = re.compile(r"[\s\-]+")


def _normalize_enum_token(raw: str) -> str:
    cleaned = raw.strip().lower()
    return _SEPARATOR_RE.sub("_", cleaned)


class CalendarEnum(StrEnum):
    """Base enumeration with stable wire serialisation across Python runtimes and versions."""

    def to_wire(self) -> str:
        """Return the canonical stable wire string for this enumeration member."""
        return str(self.value)

    def to_dict(self) -> dict[str, str]:
        """Return an explicit ``{"enum": <ClassName>, "value": <wire>}`` envelope."""
        return {"enum": type(self).__name__, "value": self.to_wire()}

    @classmethod
    def from_wire(cls, value: Self | str) -> Self:
        """Parse an enum member or normalized wire/label string (case-, space-, and hyphen-insensitive)."""
        if isinstance(value, cls):
            return value
        if isinstance(value, CalendarEnum):
            raise TypeError(
                f"Expected {cls.__name__}, got incompatible enum {type(value).__name__}."
            )
        if not isinstance(value, str):
            raise TypeError(
                f"Expected {cls.__name__} or str, got {type(value).__name__}."
            )
        token = _normalize_enum_token(value)
        if not token:
            raise ValueError(f"{cls.__name__} wire token must be non-empty.")
        for member in cls:
            if member.value == token or member.name.lower() == token:
                return member
        allowed = ", ".join(repr(m.value) for m in cls)
        raise ValueError(
            f"Unknown {cls.__name__} {value!r}; expected one of [{allowed}]."
        )

    @classmethod
    def wire_values(cls) -> tuple[str, ...]:
        """Return all canonical wire strings in declaration order."""
        return tuple(member.to_wire() for member in cls)

    @classmethod
    def json_schema(cls) -> dict[str, Any]:
        """Return a Draft 2020-12 JSON Schema fragment for this enumeration."""
        return {
            "title": cls.__name__,
            "type": "string",
            "enum": list(cls.wire_values()),
        }

    def __reduce_ex__(self, protocol: Any) -> tuple[Any, tuple[str]]:
        return (type(self).from_wire, (self.to_wire(),))


class CalendarType(CalendarEnum):
    """Functional role of a calendar specification."""

    TRADING = "trading"
    BUSINESS = "business"
    BANKING = "banking"
    CLEARING = "clearing"
    SETTLEMENT = "settlement"
    DELIVERY = "delivery"
    PRICING = "pricing"
    FIXING = "fixing"
    COMPOSITE = "composite"
    PUBLIC = "public"
    EXCHANGE = "exchange"


class BusinessDayConvention(CalendarEnum):
    """Roll convention when a calculated date falls on a non-business day."""

    UNADJUSTED = "unadjusted"
    FOLLOWING = "following"
    MODIFIED_FOLLOWING = "modified_following"
    PRECEDING = "preceding"
    MODIFIED_PRECEDING = "modified_preceding"
    NEAREST = "nearest"
    HALF_MONTH_MODIFIED_FOLLOWING = "half_month_modified_following"


class EndOfMonthPolicy(CalendarEnum):
    """Month-end alignment policy for month/quarter/year tenor shifts."""

    PRESERVE = "preserve"
    CLAMP = "clamp"
    REJECT = "reject"
    BUSINESS_MONTH_END = "business_month_end"


class OffsetType(CalendarEnum):
    """Unit classification for temporal displacements."""

    CALENDAR_DAYS = "calendar_days"
    BUSINESS_DAYS = "business_days"
    TRADING_DAYS = "trading_days"
    WEEKS = "weeks"
    MONTHS = "months"
    QUARTERS = "quarters"
    YEARS = "years"


class IntervalBoundary(CalendarEnum):
    """Endpoint inclusion semantics for date and timestamp intervals."""

    CLOSED = "closed"
    OPEN = "open"
    LEFT_CLOSED = "left_closed"
    RIGHT_CLOSED = "right_closed"


class SessionState(CalendarEnum):
    """Operational market state of an exchange or trading venue."""

    PRE_OPEN = "pre_open"
    AUCTION = "auction"
    TRADING = "trading"
    BREAK = "break"
    MAINTENANCE = "maintenance"
    HALTED = "halted"
    CLOSED = "closed"


class SessionEventType(CalendarEnum):
    """Discrete intraday lifecycle transition within a trading session."""

    OPEN = "open"
    CLOSE = "close"
    SETTLEMENT = "settlement"
    AUCTION = "auction"
    INTERRUPTION = "interruption"
    RESUMPTION = "resumption"


class HolidayType(CalendarEnum):
    """Institutional origin of a calendar holiday or non-operating day."""

    NATIONAL = "national"
    REGIONAL = "regional"
    RELIGIOUS = "religious"
    EXCHANGE = "exchange"
    BANKING = "banking"
    EMERGENCY = "emergency"
    SETTLEMENT = "settlement"
    DELIVERY = "delivery"
    ELECTION = "election"
    LUNAR = "lunar"
    OBSERVATIONAL = "observational"
    WORKING_DAY = "working_day"


class HolidayObservance(CalendarEnum):
    """Holiday observance; named weekdays are literal, workday policies use the effective weekmask."""

    NONE = "none"
    FOLLOWING = "following"
    PRECEDING = "preceding"
    NEAREST = "nearest"
    MONDAY_IF_WEEKEND = "monday_if_weekend"
    FRIDAY_IF_SATURDAY = "friday_if_saturday"
    MONDAY_IF_SUNDAY = "monday_if_sunday"
    SUBSTITUTE_WORKDAY = "substitute_workday"
    CUSTOM = "custom"


class ObservancePolicy(CalendarEnum):
    """Weekend-to-weekday shift policy for recurring fixed-date holidays."""

    NONE = "none"
    NEXT_WEEKDAY = "next_weekday"
    PREVIOUS_WEEKDAY = "previous_weekday"
    NEAREST_WEEKDAY = "nearest_weekday"
    SUBSTITUTE_DAY = "substitute_day"


class AmbiguousTimePolicy(CalendarEnum):
    """Disambiguation rule for repeated wall-clock times during DST fall-back."""

    RAISE = "raise"
    EARLIER = "earlier"
    LATER = "later"


class NonexistentTimePolicy(CalendarEnum):
    """Resolution rule for skipped wall-clock times during DST spring-forward."""

    RAISE = "raise"
    SHIFT_FORWARD = "shift_forward"
    SHIFT_BACKWARD = "shift_backward"


class DurationBasis(CalendarEnum):
    """Temporal measurement basis for delivery, pricing, and option time-to-expiry."""

    ELAPSED_TIME = "elapsed_time"
    WALL_CLOCK_TIME = "wall_clock_time"
    BUSINESS_DAYS = "business_days"
    DELIVERY_DAYS = "delivery_days"
    TRADING_TIME = "trading_time"
    CALENDAR_DAYS = "calendar_days"
    TRADING_DAYS = "trading_days"
    TRADING_HOURS = "trading_hours"
    SETTLEMENT_DAYS = "settlement_days"
    DELIVERY_HOURS = "delivery_hours"
    PEAK_HOURS = "peak_hours"
    OFF_PEAK_HOURS = "off_peak_hours"
    PRICING_DAYS = "pricing_days"
    CALENDAR_MONTHS = "calendar_months"
    CONTRACTUAL_PERIODS = "contractual_periods"


class CalendarCombination(CalendarEnum):
    """Set-algebraic rule for composing multiple calendars."""

    INTERSECTION = "intersection"
    UNION = "union"
    DIFFERENCE = "difference"
    SYMMETRIC_DIFFERENCE = "symmetric_difference"
    K_OF_N = "k_of_n"
    EXCLUSIVE = "exclusive"
    MAJORITY = "majority"
    CUSTOM = "custom"


class CalendarStatus(CalendarEnum):
    """Publication lifecycle status of a calendar schedule or revision."""

    CONFIRMED = "confirmed"
    PROJECTED = "projected"
    PROVISIONAL = "provisional"
    REVISED = "revised"
    WITHDRAWN = "withdrawn"


class CalculationPolicy(CalendarEnum):
    """Execution strictness governing fallback heuristics and unverified schedules."""

    STRICT = "strict"
    RESEARCH = "research"
    LEGACY = "legacy"


class MissingDataPolicy(CalendarEnum):
    """Handling policy for missing calendar coverage or out-of-bounds schedules."""

    RAISE = "raise"
    MASK = "mask"
    COLLECT_ERRORS = "collect_errors"
    EXPLICITLY_PERMITTED_FALLBACK = "explicitly_permitted_fallback"


class OverrideType(CalendarEnum):
    """Classification of an ad-hoc or emergency calendar amendment."""

    CLOSURE = "closure"
    REOPENING = "reopening"
    EARLY_CLOSE = "early_close"
    LATE_OPEN = "late_open"
    HOLIDAY_REPLACEMENT = "holiday_replacement"
    SESSION_AMENDMENT = "session_amendment"


class DateRuleType(CalendarEnum):
    """Structural category of a declarative date-calculation rule."""

    FIXED = "fixed"
    RELATIVE = "relative"
    RECURRING = "recurring"
    CONDITIONAL = "conditional"
    COMPOSITE = "composite"


class TenorType(CalendarEnum):
    """Granularity classification of a commodity contract maturity or delivery strip."""

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEASONAL = "seasonal"
    ANNUAL = "annual"
    IRREGULAR = "irregular"


class VerificationStatus(CalendarEnum):
    """Audit verification tier of a calendar definition or reference dataset."""

    UNVERIFIED = "unverified"
    SYNTHETIC = "synthetic"
    SOURCE_CHECKED = "source_checked"
    INDEPENDENTLY_VERIFIED = "independently_verified"
    OFFICIAL_REFERENCE_VERIFIED = "official_reference_verified"
    OFFICIALLY_VERIFIED = "officially_verified"
    CONFLICTING = "conflicting"
    STALE = "stale"
    UNSUPPORTED = "unsupported"
    SUPERSEDED = "superseded"


class CalendarVerificationPolicy(CalendarEnum):
    """Execution strictness governing verification status, freshness and fallbacks."""

    STRICT = "strict"
    PERMISSIVE = "permissive"
    RESEARCH = "research"
    SYNTHETIC = "synthetic"


ALL_CALENDAR_ENUMS: tuple[type[CalendarEnum], ...] = (
    CalendarType,
    BusinessDayConvention,
    EndOfMonthPolicy,
    OffsetType,
    IntervalBoundary,
    SessionState,
    SessionEventType,
    HolidayType,
    HolidayObservance,
    ObservancePolicy,
    AmbiguousTimePolicy,
    NonexistentTimePolicy,
    DurationBasis,
    CalendarCombination,
    CalendarStatus,
    CalculationPolicy,
    MissingDataPolicy,
    OverrideType,
    DateRuleType,
    TenorType,
    VerificationStatus,
    CalendarVerificationPolicy,
)


def serialize_enum(member: CalendarEnum) -> str:
    """Serialize any :class:`CalendarEnum` member to its stable wire token."""
    if not isinstance(member, CalendarEnum):
        raise TypeError(f"Expected CalendarEnum instance, got {type(member).__name__}.")
    return member.to_wire()


def deserialize_enum(
    enum_cls: type[CalendarEnum], raw: CalendarEnum | str
) -> CalendarEnum:
    """Deserialize ``raw`` into ``enum_cls`` using its stable wire representation."""
    if not isinstance(enum_cls, type) or not issubclass(enum_cls, CalendarEnum):
        raise TypeError(f"Expected CalendarEnum subclass, got {enum_cls!r}.")
    return enum_cls.from_wire(raw)


__all__ = (
    "ALL_CALENDAR_ENUMS",
    "AmbiguousTimePolicy",
    "BusinessDayConvention",
    "CalculationPolicy",
    "CalendarCombination",
    "CalendarEnum",
    "CalendarStatus",
    "CalendarType",
    "CalendarVerificationPolicy",
    "DateRuleType",
    "DurationBasis",
    "EndOfMonthPolicy",
    "HolidayObservance",
    "HolidayType",
    "IntervalBoundary",
    "MissingDataPolicy",
    "NonexistentTimePolicy",
    "ObservancePolicy",
    "OffsetType",
    "OverrideType",
    "SessionEventType",
    "SessionState",
    "TenorType",
    "VerificationStatus",
    "deserialize_enum",
    "serialize_enum",
)
