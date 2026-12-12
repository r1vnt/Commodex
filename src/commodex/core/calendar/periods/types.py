from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import date, time, timedelta
from decimal import Decimal
from types import MappingProxyType

from ..lifecycle.types import _freeze, content_hash, instant
from ..types import CalendarProvenance, IntervalSet, TimeInterval, UTCTimestamp
from .enums import *
from .exceptions import *


def text(value):
    if type(value) is not str or not value.strip():
        raise InvalidPricingPeriodError("Expected a nonempty period identifier.")
    return value


def decimal(value):
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise TypeError("Use Decimal, integer or numeric text for period weights.")
    value = Decimal(value)
    if not value.is_finite():
        raise NonFinitePeriodWeightError("Period weights must be finite.")
    digits = value.as_tuple()
    if len(digits.digits) > 1000 or abs(digits.exponent) > 1000:
        raise InvalidPeriodWeightError("Period numeric input exceeds resource limits.")
    return value


def provenance(value):
    values = (value,) if isinstance(value, CalendarProvenance) else tuple(value)
    if any(not isinstance(source, CalendarProvenance) for source in values):
        raise TypeError("Expected CalendarProvenance records.")
    return _freeze(values)


def record_metadata(record):
    for name in ("published_at", "recorded_at"):
        if getattr(record, name) is not None:
            object.__setattr__(record, name, instant(getattr(record, name)))
    if (
        type(record.effective_from) is not date
        or record.effective_to is not None
        and (
            type(record.effective_to) is not date
            or record.effective_to <= record.effective_from
        )
    ):
        raise InvalidPeriodProfileError(
            "Definition effective dates use a nonempty half-open range."
        )
    object.__setattr__(record, "provenance", provenance(record.provenance))
    text(record.version)


def period_hash(value):
    return content_hash(
        {
            f.name: getattr(value, f.name)
            for f in fields(value)
            if f.name != "content_hash"
        }
    )


@dataclass(frozen=True, slots=True)
class DeliveryProfile:
    profile_id: str
    kind: str = "baseload"
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)
    time_windows: tuple[tuple[time, time], ...] = ()
    eligibility: str = "all"
    calendar_id: str | None = None
    explicit_intervals: IntervalSet | None = None
    resolution: timedelta | None = None
    version: str = "1"
    effective_from: date = date.min
    effective_to: date | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    is_projected: bool = False
    provenance: tuple[CalendarProvenance, ...] = ()

    def __post_init__(self):
        text(self.profile_id)
        record_metadata(self)
        if self.kind not in (
            "baseload",
            "peakload",
            "offpeak",
            "weekday",
            "weekend",
            "holiday",
            "overnight",
            "daytime",
            "super_peak",
            "custom",
            "explicit",
        ):
            raise InvalidPeriodProfileError("Unknown delivery profile kind.")
        object.__setattr__(self, "weekdays", tuple(self.weekdays))
        object.__setattr__(
            self, "time_windows", tuple(tuple(w) for w in self.time_windows)
        )
        if any(type(d) is not int or not 0 <= d <= 6 for d in self.weekdays) or len(
            set(self.weekdays)
        ) != len(self.weekdays):
            raise InvalidPeriodProfileError("Invalid delivery weekdays.")
        if any(
            type(a) is not time or type(b) is not time or a.tzinfo or b.tzinfo or a == b
            for a, b in self.time_windows
        ):
            raise InvalidPeriodProfileError(
                "Clock windows require distinct timezone-naive times."
            )
        if (
            self.kind
            in ("peakload", "offpeak", "overnight", "daytime", "super_peak", "custom")
            and not self.time_windows
        ):
            raise MissingPeriodContextError(
                "A load profile needs its explicit product-specific clock windows."
            )
        if self.kind == "explicit" and self.explicit_intervals is None:
            raise MissingPeriodContextError(
                "Explicit delivery profile requires its actual interval set."
            )
        if self.eligibility not in ("all", "business", "trading", "holiday"):
            raise InvalidPeriodProfileError("Unknown delivery eligibility.")
        if self.resolution is not None and (
            not isinstance(self.resolution, timedelta) or self.resolution <= timedelta()
        ):
            raise InvalidPeriodProfileError("Delivery resolution must be positive.")


@dataclass(frozen=True, slots=True)
class OperationalYearDefinition:
    definition_id: str
    year_type: OperationalYearType
    start_month: int
    start_day: int
    start_time: time = time(0)
    timezone: str = "UTC"
    year_label_policy: str = "start_year"
    commodity_id: str | None = None
    product_id: str | None = None
    region_id: str | None = None
    version: str = "1"
    effective_from: date = date.min
    effective_to: date | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    provenance: tuple[CalendarProvenance, ...] = ()

    def __post_init__(self):
        text(self.definition_id)
        record_metadata(self)
        object.__setattr__(
            self, "year_type", OperationalYearType.from_wire(self.year_type)
        )
        date(2000, self.start_month, self.start_day)
        if (self.start_month, self.start_day) == (2, 29):
            raise InvalidPeriodProfileError(
                "Annual leap-day starts require an explicit custom rule."
            )
        if self.year_label_policy not in (
            "start_year",
            "end_year",
            "dual_year",
            "full_dual_year",
            "explicit_vintage",
        ):
            raise InvalidPeriodProfileError("Unknown operational year naming policy.")
        from zoneinfo import ZoneInfo

        ZoneInfo(self.timezone)


@dataclass(frozen=True, slots=True)
class PricingPeriodProfile:
    profile_id: str
    timezone: str
    day_boundary: time = time(0)
    day_label: str = "start"
    commodity_id: str | None = None
    product_id: str | None = None
    market_id: str | None = None
    calendar_id: str | None = None
    notation_profile: str = "UNIVERSAL"
    monthly_resolution: str | None = None
    spot_policy: str | None = None
    spot_lag: int = 0
    balance_policy: str | None = None
    balance_policies: tuple[tuple[str, str], ...] = ()
    balance_cutoff: time | None = None
    weekend_days: tuple[int, ...] = ()
    week_start: int = 0
    seasons: tuple[object, ...] = ()
    operational_years: tuple[OperationalYearDefinition, ...] = ()
    delivery_profile: DeliveryProfile | None = None
    default_weighting_method: WeightingMethod | None = None
    aliases: tuple[tuple[str, str], ...] = ()
    ambiguous_time: str = "raise"
    nonexistent_time: str = "raise"
    fixed_offset: timedelta | None = None
    version: str = "1"
    effective_from: date = date.min
    effective_to: date | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    verification_status: str = "unverified"
    is_projected: bool = False
    provenance: tuple[CalendarProvenance, ...] = ()
    knowledge_basis: str = "system"

    def __post_init__(self):
        text(self.profile_id)
        record_metadata(self)
        if self.knowledge_basis not in ("public", "system"):
            raise InvalidPeriodProfileError(
                "Profile knowledge basis must be public or system."
            )
        from zoneinfo import ZoneInfo

        ZoneInfo(self.timezone)
        if type(self.day_boundary) is not time or self.day_boundary.tzinfo is not None:
            raise InvalidPeriodProfileError(
                "Operational boundary must be a local clock time."
            )
        if self.day_label not in ("start", "end"):
            raise InvalidPeriodProfileError(
                "Operational day labels must name the start or end date."
            )
        if type(self.week_start) is not int or not 0 <= self.week_start <= 6:
            raise InvalidPeriodProfileError("Week start must lie in 0..6.")
        if (
            any(type(day) is not int or not 0 <= day <= 6 for day in self.weekend_days)
            or len(set(self.weekend_days)) >= 7
        ):
            raise InvalidPeriodProfileError(
                "Weekend blocks need a valid proper subset of weekdays."
            )
        if self.monthly_resolution not in (
            None,
            "calendar",
            "eligible",
            "listed",
            "active",
            "most_liquid",
        ):
            raise InvalidPeriodProfileError("Unknown relative month policy.")
        if type(self.spot_lag) is not int:
            raise InvalidPeriodProfileError("Spot lag must be an integer.")
        for name in ("weekend_days", "seasons", "operational_years", "aliases"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        object.__setattr__(
            self,
            "balance_policies",
            tuple((text(a), text(b)) for a, b in self.balance_policies),
        )
        if len({a for a, b in self.balance_policies}) != len(self.balance_policies):
            raise InvalidPeriodProfileError("Duplicate balance policy kind.")
        object.__setattr__(
            self, "aliases", tuple((text(a), text(b)) for a, b in self.aliases)
        )
        if len({a for a, b in self.aliases}) != len(self.aliases):
            raise InvalidPeriodProfileError("Duplicate profile alias.")
        if self.fixed_offset is not None:
            from datetime import timezone

            timezone(self.fixed_offset)
        if type(self.is_projected) is not bool:
            raise TypeError("is_projected must be bool.")
        if self.default_weighting_method is not None:
            object.__setattr__(
                self,
                "default_weighting_method",
                WeightingMethod.from_wire(self.default_weighting_method),
            )


@dataclass(frozen=True, slots=True)
class PricingPeriodContext:
    reference_timestamp: UTCTimestamp
    as_of: UTCTimestamp
    commodity_id: str | None = None
    product_id: str | None = None
    market_id: str | None = None
    benchmark_id: str | None = None
    calendar_id: str | None = None
    delivery_calendar_id: str | None = None
    pricing_calendar_id: str | None = None
    notation_profile: str = "UNIVERSAL"
    period_profile: object | None = None
    anchor_type: str = "calendar_date"
    listing_policy: str | None = None
    allow_projected: bool = False
    strict: bool = True
    calendars: object = field(default_factory=dict)
    calendar_versions: tuple[str, ...] = ()
    contract_chain: tuple[object, ...] = ()
    events: object = field(default_factory=dict)
    explicit_start: UTCTimestamp | None = None
    explicit_end: UTCTimestamp | None = None
    empty_policy: str = "return_empty"
    unknown_publication: str = "raise"

    def __post_init__(self):
        for name in ("reference_timestamp", "as_of", "explicit_start", "explicit_end"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        if type(self.strict) is not bool or type(self.allow_projected) is not bool:
            raise TypeError("Calculation policies must be bool.")
        from ..registry import CalendarRegistry

        calendars = {
            key: (value.snapshot() if isinstance(value, CalendarRegistry) else value)
            for key, value in self.calendars.items()
        }
        object.__setattr__(self, "calendars", MappingProxyType(calendars))
        object.__setattr__(self, "events", MappingProxyType(dict(self.events)))
        object.__setattr__(self, "contract_chain", tuple(self.contract_chain))
        object.__setattr__(self, "calendar_versions", tuple(self.calendar_versions))
        if self.empty_policy not in ("raise", "return_empty"):
            raise InvalidPeriodProfileError("Unknown empty-period policy.")
        if (
            self.unknown_publication not in ("raise", "include_unpublished")
            or self.strict
            and self.unknown_publication != "raise"
        ):
            raise InvalidPeriodProfileError(
                "Strict historical resolution rejects unknown calendar publication times."
            )


@dataclass(frozen=True, slots=True)
class PricingPeriod:
    period_id: str
    tenor: object
    period_type: PeriodType
    purpose: PeriodPurpose
    start: UTCTimestamp
    end: UTCTimestamp
    eligible_intervals: IntervalSet
    timezone: str
    profile_id: str
    profile_version: str
    as_of: UTCTimestamp
    commodity_id: str | None = None
    product_id: str | None = None
    market_id: str | None = None
    benchmark_id: str | None = None
    calendar_id: str | None = None
    reference_timestamp: UTCTimestamp | None = None
    is_partial: bool = False
    is_projected: bool = False
    provenance: tuple[CalendarProvenance, ...] = ()
    calendar_versions: tuple[str, ...] = ()
    timezone_version: str | None = None
    trace: tuple[object, ...] = ()
    profile: PricingPeriodProfile | None = None
    content_hash: str = field(init=False)

    def __post_init__(self):
        text(self.period_id)
        text(self.profile_id)
        text(self.profile_version)
        for name in ("start", "end", "as_of", "reference_timestamp"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        object.__setattr__(self, "period_type", PeriodType.from_wire(self.period_type))
        object.__setattr__(self, "purpose", PeriodPurpose.from_wire(self.purpose))
        if self.start > self.end:
            raise InvalidPeriodBoundaryError("Period boundaries are reversed.")
        if not isinstance(self.eligible_intervals, IntervalSet) or any(
            not isinstance(i, TimeInterval) or i.start < self.start or i.end > self.end
            for i in self.eligible_intervals
        ):
            raise InvalidPeriodBoundaryError(
                "Eligible time intervals must lie within nominal period boundaries."
            )
        object.__setattr__(self, "provenance", provenance(self.provenance))
        object.__setattr__(self, "trace", _freeze(tuple(self.trace)))
        object.__setattr__(self, "calendar_versions", tuple(self.calendar_versions))
        object.__setattr__(self, "content_hash", period_hash(self))

    def delivery_hours(self, profile: str = "BASELOAD", **options):
        """Return exact elapsed delivery hours for this period under ``profile``/product."""
        from ..delivery_periods import delivery_schedule

        return delivery_schedule(
            self, product=options.pop("product", profile), **options
        ).delivery_hours


@dataclass(frozen=True, slots=True)
class PeriodWeight:
    period_id: str
    raw_weight: Decimal
    normalised_weight: Decimal | None
    weight_unit: str
    weighting_method: WeightingMethod
    eligible_interval_count: int | None = None
    observation_count: int | None = None
    is_projected: bool = False
    provenance: tuple[CalendarProvenance, ...] = ()

    def __post_init__(self):
        text(self.period_id)
        text(self.weight_unit)
        object.__setattr__(self, "raw_weight", decimal(self.raw_weight))
        if self.normalised_weight is not None:
            object.__setattr__(
                self, "normalised_weight", decimal(self.normalised_weight)
            )
        object.__setattr__(
            self, "weighting_method", WeightingMethod.from_wire(self.weighting_method)
        )
        object.__setattr__(self, "provenance", provenance(self.provenance))
        if (
            self.raw_weight < 0
            or self.normalised_weight is not None
            and self.normalised_weight < 0
        ):
            raise NegativePeriodWeightError(
                "Ordinary averaging weights must be nonnegative."
            )


@dataclass(frozen=True, slots=True)
class PeriodWeightSet:
    parent_period_id: str
    component_weights: tuple[PeriodWeight, ...]
    total_raw_weight: Decimal
    weight_unit: str
    weighting_method: WeightingMethod
    calendar_versions: tuple[str, ...]
    profile_version: str
    as_of: UTCTimestamp
    is_complete: bool
    warnings: tuple[str, ...] = ()
    normalisation_raw_weight: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "component_weights", tuple(self.component_weights))
        object.__setattr__(self, "calendar_versions", tuple(self.calendar_versions))
        object.__setattr__(self, "warnings", tuple(self.warnings))
        object.__setattr__(self, "total_raw_weight", decimal(self.total_raw_weight))
        object.__setattr__(self, "as_of", instant(self.as_of))
        object.__setattr__(
            self, "weighting_method", WeightingMethod.from_wire(self.weighting_method)
        )
        if self.normalisation_raw_weight is not None:
            object.__setattr__(
                self, "normalisation_raw_weight", decimal(self.normalisation_raw_weight)
            )


@dataclass(frozen=True, slots=True)
class QuantityInterval:
    interval: TimeInterval
    quantity: Decimal
    unit: str
    quantity_basis: QuantityBasis = QuantityBasis.TOTAL_QUANTITY
    is_projected: bool = False
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    provenance: tuple[CalendarProvenance, ...] = ()
    rate_period: timedelta | None = None
    quantity_id: str | None = None
    quantity_kind: str = "physical"

    def __post_init__(self):
        if not isinstance(self.interval, TimeInterval) or self.interval.is_empty():
            raise InvalidPeriodBoundaryError("Quantity intervals must be nonempty.")
        object.__setattr__(self, "quantity", decimal(self.quantity))
        text(self.unit)
        if self.quantity < 0:
            raise NegativePeriodWeightError(
                "Ordinary quantity weights must be nonnegative."
            )
        object.__setattr__(
            self, "quantity_basis", QuantityBasis.from_wire(self.quantity_basis)
        )
        if self.quantity_kind not in ("physical", "market_volume"):
            raise InvalidPeriodWeightError(
                "Quantity kind must distinguish physical exposure from observed market volume."
            )
        for name in ("published_at", "recorded_at"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        object.__setattr__(self, "provenance", provenance(self.provenance))
        if self.rate_period is not None and (
            not isinstance(self.rate_period, timedelta)
            or self.rate_period <= timedelta()
        ):
            raise InvalidPeriodWeightError(
                "Rate integration needs a positive denominator duration."
            )
