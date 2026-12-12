"""Versioned physical operations, separate from trading and commercial quantities.

Rules are supplied by a caller-owned ReferenceLedger. No harvest, port, auction,
compliance or payment dates are implied by a domain name. All date ranges are
half open, local clocks use explicit timezone rules and searches are bounded.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from types import MappingProxyType
from urllib.parse import quote
from zoneinfo import ZoneInfo

from ..business_days import add_business_days
from ..exceptions import HistoricalDataUnavailableError, MissingReferenceDataError
from ..historical import bind_calendar
from ..lifecycle.types import _freeze
from ..reference import ReferenceLedger, ReferenceResolution
from ..registry import CalendarRegistry
from ..settlement_calendars import SettlementLagRule, resolve_payment_date
from ..types import CalendarProvenance, LocalTimestamp, TimeInterval, UTCTimestamp
from ..versioning import CalendarVersionHistory


def _text(value: object) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError("Market scope identifiers must be nonempty strings.")
    return value.strip()


def _day(value: object) -> date:
    if type(value) is not date:
        raise TypeError("Operational labels must be exact dates.")
    return value


def _bound(value: int, name: str, maximum: int = 100000) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{name} must be an integer in 1..{maximum}.")
    return value


def market_rule_id(
    family: str,
    market_id: str,
    *,
    domain: str = "physical",
    scheme_id: str | None = None,
    vintage: int | None = None,
) -> str:
    """Unambiguous identity: operational water never shares an entitlement rule.

    Environmental identities include both programme and vintage; neither may
    be silently inherited from another instrument or compliance year.
    """
    if domain not in ("physical", "environmental", "organised"):
        raise ValueError("Unknown operational market domain.")
    if domain == "environmental" and (scheme_id is None or vintage is None):
        raise ValueError(
            "Environmental rules require an explicit scheme_id and vintage."
        )
    if vintage is not None and (type(vintage) is not int or not 1 <= vintage <= 9999):
        raise ValueError("Vintage must be an explicit calendar year.")
    parts = (
        domain,
        _text(family),
        _text(market_id),
        _text(scheme_id) if scheme_id is not None else "",
        str(vintage) if vintage is not None else "",
    )
    return "OPERATIONAL:" + ":".join(quote(part, safe="") for part in parts)


@dataclass(frozen=True, slots=True)
class PhysicalMarketConvention:
    """Resolved contract operations and their immutable source/version evidence."""

    family: str
    market_id: str
    commodity_id: str
    location_id: str
    timezone: str
    operations: Mapping
    resolution: ReferenceResolution
    domain: str = "physical"
    scheme_id: str | None = None
    vintage: int | None = None
    policy: Mapping = field(default_factory=dict)

    def __post_init__(self) -> None:
        for key in ("family", "market_id", "commodity_id", "location_id"):
            _text(getattr(self, key))
        ZoneInfo(self.timezone)
        if not isinstance(self.resolution, ReferenceResolution):
            raise TypeError("Convention requires a historical reference resolution.")
        if not isinstance(self.operations, Mapping) or not self.operations:
            raise ValueError("Declare at least one supported operational rule.")
        for rule in self.operations.values():
            _validate_rule(rule)
        object.__setattr__(self, "operations", _freeze(self.operations))
        object.__setattr__(self, "policy", _freeze(self.policy))
        expected = market_rule_id(
            self.family,
            self.market_id,
            domain=self.domain,
            scheme_id=self.scheme_id,
            vintage=self.vintage,
        )
        if self.resolution.entity_id != expected:
            raise ValueError(
                "Convention scope conflicts with its reference resolution."
            )

    @property
    def is_projected(self) -> bool:
        return self.resolution.is_projected

    @property
    def provenance(self) -> tuple[CalendarProvenance, ...]:
        return tuple(
            CalendarProvenance(
                source_id=r.source.source_id,
                source_name=r.source.issuer,
                source_url=r.source.url,
                document_title=r.source.document,
                document_section=r.source.section,
                published_at=r.public_from(),
                status="projected" if self.is_projected else "confirmed",
                verification_status=(
                    r.verification_status
                    if r.verification_status != "source_checked"
                    else "unverified"
                ),
            )
            for r in self.resolution.records
        )


@dataclass(frozen=True, slots=True)
class PhysicalDeliveryWindow:
    operation: str
    delivery_date: date
    interval: TimeInterval
    timezone: str

    def __post_init__(self) -> None:
        _text(self.operation)
        _day(self.delivery_date)
        if not isinstance(self.interval, TimeInterval) or self.interval.is_empty():
            raise ValueError(
                "Operational windows must be nonempty half-open intervals."
            )
        ZoneInfo(self.timezone)


@dataclass(frozen=True, slots=True)
class PhysicalEvent:
    """A dated operation retaining public/system cutoffs and the exact source records."""

    event_id: str
    operation: str
    operational_date: date
    value: object
    convention: PhysicalMarketConvention
    calendar_versions: tuple[tuple[str | None, str | None], ...] = ()
    is_projected: bool = False

    def __post_init__(self) -> None:
        _text(self.event_id)
        _text(self.operation)
        _day(self.operational_date)
        if not isinstance(self.convention, PhysicalMarketConvention):
            raise TypeError("Events require a scoped physical market convention.")
        object.__setattr__(self, "calendar_versions", tuple(self.calendar_versions))
        if type(self.is_projected) is not bool:
            raise TypeError("Projection flag must be Boolean.")

    @property
    def as_of(self) -> UTCTimestamp:
        return self.convention.resolution.as_of

    @property
    def recorded_as_of(self) -> UTCTimestamp | None:
        return self.convention.resolution.recorded_as_of


@dataclass(frozen=True, slots=True)
class PhysicalSchedule:
    market_id: str
    operation: str
    events: tuple[PhysicalEvent, ...]
    as_of: UTCTimestamp
    recorded_as_of: UTCTimestamp | None = None

    def __post_init__(self) -> None:
        _text(self.market_id)
        _text(self.operation)
        events = tuple(self.events)
        if any(
            not isinstance(event, PhysicalEvent)
            or event.operation != self.operation
            or event.convention.market_id != self.market_id
            for event in events
        ):
            raise ValueError("Schedule events must share the market and operation.")
        if any(
            event.as_of != self.as_of or event.recorded_as_of != self.recorded_as_of
            for event in events
        ):
            raise ValueError("Schedule events must share both information cutoffs.")
        if any(
            a.operational_date >= b.operational_date
            for a, b in itertools.pairwise(events)
        ):
            raise ValueError("Operational schedule dates must be strictly ordered.")
        object.__setattr__(self, "events", events)


_RULE_FIELDS = {
    "day": {"kind", "weekdays", "months", "calendar_id"},
    "window": {
        "kind",
        "weekdays",
        "months",
        "calendar_id",
        "start_local",
        "end_local",
        "start_day_offset",
        "end_day_offset",
        "ambiguous_time",
        "nonexistent_time",
    },
    "deadline": {
        "kind",
        "local_clock",
        "calendar_day_offset",
        "business_day_offset",
        "calendar_id",
        "ambiguous_time",
        "nonexistent_time",
    },
    "payment": {"kind", "calendar_id", "lag_rule", "anchor_kind"},
    "period": {"kind", "profile"},
    "fixings": {"kind", "reference_entity_id", "calendar_id"},
}


def _validate_rule(rule: Mapping) -> None:
    if not isinstance(rule, Mapping) or rule.get("kind") not in _RULE_FIELDS:
        raise ValueError("Declare a supported operational rule kind.")
    kind = rule["kind"]
    if set(rule) - _RULE_FIELDS[kind]:
        raise ValueError("Unknown operational rule parameters.")
    if (
        kind in ("day", "window")
        and "weekdays" not in rule
        and "calendar_id" not in rule
    ):
        raise MissingReferenceDataError(
            "Declare eligible weekdays or a named operational calendar."
        )
    for name, first, last in (("weekdays", 0, 6), ("months", 1, 12)):
        if name in rule:
            values = rule[name]
            if not isinstance(values, (tuple, list)) or any(
                type(v) is not int or not first <= v <= last for v in values
            ):
                raise ValueError(f"Invalid operational {name}.")
    if "calendar_id" in rule:
        _text(rule["calendar_id"])
    for name in (
        "start_day_offset",
        "end_day_offset",
        "calendar_day_offset",
        "business_day_offset",
    ):
        if name in rule and (type(rule[name]) is not int or abs(rule[name]) > 36600):
            raise ValueError("Operational day offsets must be bounded integers.")
    if rule.get("business_day_offset") and "calendar_id" not in rule:
        raise MissingReferenceDataError(
            "Business-day deadlines require a named calendar."
        )
    for name in ("ambiguous_time", "nonexistent_time"):
        if name in rule and rule[name] not in (
            ("raise", "earlier", "later")
            if name == "ambiguous_time"
            else ("raise", "shift_forward", "shift_backward")
        ):
            raise ValueError("Unknown local-time resolution policy.")
    required = {
        "window": ("start_local", "end_local"),
        "deadline": ("local_clock",),
        "payment": ("calendar_id", "lag_rule", "anchor_kind"),
        "period": ("profile",),
        "fixings": ("reference_entity_id", "calendar_id"),
    }.get(kind, ())
    if any(name not in rule for name in required):
        raise MissingReferenceDataError(
            f"Missing declared parameters for {kind} operation."
        )
    for name in ("start_local", "end_local", "local_clock"):
        if name in rule:
            clock = time.fromisoformat(rule[name])
            if clock.tzinfo is not None:
                raise ValueError("Operational clocks must be local naive times.")
    if kind == "payment":
        from ..settlement_calendars import SettlementAnchorKind

        SettlementLagRule(**rule["lag_rule"])
        SettlementAnchorKind.from_wire(rule["anchor_kind"])
    if kind == "fixings":
        _text(rule["reference_entity_id"])
    if kind == "period":
        _profile_parameters(rule)


def _profile_parameters(rule: Mapping) -> dict:
    if not isinstance(rule["profile"], Mapping):
        raise TypeError("Observation profiles must be declared parameter mappings.")
    profile_data = dict(rule["profile"])
    allowed = {"day_boundary", "monthly_resolution", "week_start", "weekend_days"}
    if set(profile_data) - allowed or not {"day_boundary", "monthly_resolution"} <= set(
        profile_data
    ):
        raise ValueError(
            "Observation profile needs explicit day_boundary/monthly_resolution and known parameters."
        )
    profile_data["day_boundary"] = time.fromisoformat(profile_data["day_boundary"])
    if profile_data["day_boundary"].tzinfo is not None:
        raise ValueError("Observation day boundaries must be local naive clocks.")
    return profile_data


@dataclass(frozen=True, slots=True)
class PhysicalMarketRegistry:
    """Caller-owned immutable ledger and pinned named-calendar snapshots.

    calendar_histories are authoritative for their exact identifiers and support
    both public knowledge and recorded-time replay. A simple CalendarRegistry
    remains sufficient for public-only calculations. Registration preserves the
    original pinned histories rather than consulting a subsequently edited map.
    """

    ledger: ReferenceLedger = field(default_factory=ReferenceLedger)
    calendars: CalendarRegistry | None = None
    calendar_histories: Mapping[str, CalendarVersionHistory] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        if not isinstance(self.ledger, ReferenceLedger):
            raise TypeError("Operational registry requires ReferenceLedger.")
        if self.calendars is not None:
            if not isinstance(self.calendars, CalendarRegistry):
                raise TypeError("Named calendars require CalendarRegistry.")
            object.__setattr__(self, "calendars", self.calendars.snapshot())
        if not isinstance(self.calendar_histories, Mapping):
            raise TypeError(
                "calendar_histories must map calendar IDs to CalendarVersionHistory snapshots."
            )
        from ..serialisation import immutable_copy

        pinned = {}
        for identifier, history in self.calendar_histories.items():
            if not isinstance(history, CalendarVersionHistory):
                raise TypeError(
                    "Named historical calendars require CalendarVersionHistory."
                )
            if (
                _text(identifier) != history.calendar_id
                or identifier != history.calendar_id
            ):
                raise ValueError(
                    "Calendar history mapping key must match its calendar identity."
                )
            pinned[identifier] = immutable_copy(history)
        object.__setattr__(self, "calendar_histories", MappingProxyType(pinned))

    def register(self, *records) -> PhysicalMarketRegistry:
        return PhysicalMarketRegistry(
            self.ledger.append(*records), self.calendars, self.calendar_histories
        )

    def resolve(
        self,
        family: str,
        market_id: str,
        *,
        on_date: date,
        as_of: UTCTimestamp,
        supported_operations: frozenset[str],
        domain: str = "physical",
        scheme_id: str | None = None,
        vintage: int | None = None,
        recorded_as_of: UTCTimestamp | None = None,
        knowledge: str = "public",
        allow_projected: bool = False,
        minimum_verification: str = "independently_verified",
    ) -> PhysicalMarketCalendar:
        entity = market_rule_id(
            family, market_id, domain=domain, scheme_id=scheme_id, vintage=vintage
        )
        resolution = self.ledger.lookup(
            entity,
            applicability={"calendar_date": _day(on_date)},
            as_of=as_of,
            recorded_as_of=recorded_as_of,
            knowledge=knowledge,
            allow_projected=allow_projected,
            minimum_verification=minimum_verification,
        )
        if any(
            record.category != "operational_market" for record in resolution.records
        ):
            raise ValueError(
                "Operational conventions require operational_market reference records."
            )
        payload = resolution.value
        fields = {
            "family",
            "market_id",
            "commodity_id",
            "location_id",
            "timezone",
            "operations",
            "domain",
            "scheme_id",
            "vintage",
        }
        if set(payload) - fields or not {
            "family",
            "market_id",
            "commodity_id",
            "location_id",
            "timezone",
            "operations",
            "domain",
        } <= set(payload):
            raise ValueError("Unknown or missing physical market convention fields.")
        expected = {
            "family": family,
            "market_id": market_id,
            "domain": domain,
            "scheme_id": scheme_id,
            "vintage": vintage,
        }
        if any(payload.get(key) != value for key, value in expected.items()):
            raise ValueError(
                "Reference convention conflicts with requested market/scheme/vintage scope."
            )
        operations = payload["operations"]
        if (
            not isinstance(operations, Mapping)
            or not operations
            or set(operations) - supported_operations
        ):
            raise ValueError("Unsupported operation for this market family.")
        for rule in operations.values():
            _validate_rule(rule)
        convention = PhysicalMarketConvention(
            resolution=resolution,
            policy={
                "minimum_verification": minimum_verification,
                "allow_projected": allow_projected,
                "knowledge": knowledge,
            },
            **payload,
        )
        return PhysicalMarketCalendar(
            convention,
            self,
            supported_operations,
            allow_projected,
            minimum_verification,
        )


@dataclass(frozen=True, slots=True)
class PhysicalMarketCalendar:
    convention: PhysicalMarketConvention
    registry: PhysicalMarketRegistry
    supported_operations: frozenset[str]
    allow_projected: bool = False
    minimum_verification: str = "independently_verified"

    def _dated(self, day: date) -> PhysicalMarketCalendar:
        """Re-resolve effective amendments for each requested operational date."""
        c = self.convention
        return self.registry.resolve(
            c.family,
            c.market_id,
            on_date=_day(day),
            as_of=c.resolution.as_of,
            supported_operations=self.supported_operations,
            domain=c.domain,
            scheme_id=c.scheme_id,
            vintage=c.vintage,
            recorded_as_of=c.resolution.recorded_as_of,
            knowledge=c.resolution.knowledge,
            allow_projected=self.allow_projected,
            minimum_verification=self.minimum_verification,
        )

    def _calendar(self, rule: Mapping):
        identifier = rule.get("calendar_id")
        if identifier is None:
            return None
        r = self.convention.resolution
        history = self.registry.calendar_histories.get(identifier)
        if history is not None:
            return bind_calendar(
                history,
                calendar_id=identifier,
                as_of=r.as_of,
                recorded_as_of=r.recorded_as_of,
                allow_projected=self.allow_projected,
            )
        if r.recorded_as_of is not None:
            raise MissingReferenceDataError(
                f"Operational calendar {identifier!r} requires an explicit calendar_histories snapshot for recorded-time replay."
            )
        if self.registry.calendars is None:
            raise MissingReferenceDataError(
                f"Operational calendar {identifier!r} requires a calendar registry."
            )
        return bind_calendar(
            registry=self.registry.calendars,
            calendar_id=identifier,
            as_of=r.as_of,
            allow_projected=self.allow_projected,
        )

    def _eligible(self, day: date, rule: Mapping, calendar) -> bool:
        if "weekdays" in rule and day.weekday() not in rule["weekdays"]:
            return False
        if "months" in rule and day.month not in rule["months"]:
            return False
        return calendar is None or calendar.is_business_day(day)

    def _clock(self, day: date, clock: str, rule: Mapping) -> UTCTimestamp:
        return LocalTimestamp.from_parts(
            day, time.fromisoformat(clock), self.convention.timezone
        ).to_utc(
            ambiguous=rule.get("ambiguous_time", "raise"),
            nonexistent=rule.get("nonexistent_time", "raise"),
        )

    def get_event(self, operation: str, day: date) -> PhysicalEvent:
        current = self._dated(day)
        return current._event(operation, day)

    def _event(self, operation: str, day: date) -> PhysicalEvent:
        rule = self.convention.operations.get(operation)
        if rule is None:
            raise MissingReferenceDataError(
                f"No declared {operation!r} operation for {self.convention.market_id!r}."
            )
        calendar = self._calendar(rule)
        kind = rule["kind"]
        if kind == "day":
            value = self._eligible(day, rule, calendar)
        elif kind == "window":
            if not self._eligible(day, rule, calendar):
                raise HistoricalDataUnavailableError(
                    "Operational date is not eligible for the declared window."
                )
            start = self._clock(
                day + timedelta(days=rule.get("start_day_offset", 0)),
                rule["start_local"],
                rule,
            )
            end = self._clock(
                day + timedelta(days=rule.get("end_day_offset", 0)),
                rule["end_local"],
                rule,
            )
            value = PhysicalDeliveryWindow(
                operation, day, TimeInterval(start, end), self.convention.timezone
            )
        elif kind == "deadline":
            label = day + timedelta(days=rule.get("calendar_day_offset", 0))
            if rule.get("business_day_offset"):
                result = add_business_days(
                    label, rule["business_day_offset"], calendar=calendar
                )
                label = getattr(result, "value", result)
            if calendar is not None:
                calendar.resolve(label)
            value = self._clock(label, rule["local_clock"], rule)
        elif kind == "payment":
            value = resolve_payment_date(
                day,
                lag_rule=SettlementLagRule(**rule["lag_rule"]),
                anchor_kind=rule["anchor_kind"],
                payment_calendar=calendar,
                calendar_id=rule["calendar_id"],
                as_of=self.convention.resolution.as_of,
                recorded_as_of=self.convention.resolution.recorded_as_of,
                allow_projected=self.allow_projected,
            )
        else:
            raise ValueError(
                "Period/fixing operations require get_observation_period or get_fixing_schedule."
            )
        report = calendar.report(None) if calendar is not None else None
        versions = (
            value.calendar_versions
            if kind == "payment"
            else (report.calendar_versions if report is not None else ())
        )
        projected = (
            self.convention.is_projected
            or getattr(value, "is_projected", False)
            or (report.is_projected if report is not None else False)
        )
        event_id = f"{self.convention.resolution.entity_id}:{quote(operation, safe='')}:{day.isoformat()}"
        return PhysicalEvent(
            event_id, operation, day, value, self.convention, versions, projected
        )

    def is_operational_day(self, day: date, *, operation: str) -> bool:
        current = self._dated(day)
        rule = current.convention.operations.get(operation)
        if rule is None or rule["kind"] not in ("day", "window"):
            raise MissingReferenceDataError(
                "Eligibility requires a declared day/window operation."
            )
        return current._eligible(day, rule, current._calendar(rule))

    def is_delivery_day(self, day: date) -> bool:
        return self.is_operational_day(day, operation="delivery")

    def get_delivery_window(self, day: date) -> PhysicalEvent:
        return self.get_event("delivery", day)

    def get_nomination_deadline(self, day: date) -> PhysicalEvent:
        return self.get_event("nomination", day)

    def get_inspection_window(self, day: date) -> PhysicalEvent:
        return self.get_event("inspection", day)

    def get_settlement_date(self, day: date) -> PhysicalEvent:
        return self.get_event("settlement", day)

    def get_next_eligible_delivery(
        self, day: date, *, max_days: int = 366
    ) -> PhysicalEvent:
        _bound(max_days, "max_days", 36600)
        for offset in range(max_days):
            candidate = _day(day) + timedelta(days=offset)
            if self.is_delivery_day(candidate):
                return self.get_delivery_window(candidate)
        raise HistoricalDataUnavailableError(
            "No eligible delivery within the declared search bound."
        )

    def generate_schedule(
        self, start: date, end: date, *, operation: str, max_days: int = 3660
    ) -> PhysicalSchedule:
        _bound(max_days, "max_days", 36600)
        count = (_day(end) - _day(start)).days
        if not 0 < count <= max_days:
            raise ValueError("Schedule range must be nonempty and within max_days.")
        events = []
        for offset in range(count):
            day = start + timedelta(days=offset)
            current = self._dated(day)
            rule = current.convention.operations.get(operation)
            if rule is None:
                raise MissingReferenceDataError(
                    "No declared operation for schedule date."
                )
            if rule["kind"] in ("day", "window") and not current.is_operational_day(
                day, operation=operation
            ):
                continue
            events.append(current._event(operation, day))
        r = self.convention.resolution
        return PhysicalSchedule(
            self.convention.market_id,
            operation,
            tuple(events),
            r.as_of,
            r.recorded_as_of,
        )

    def _assert_period_convention(self, period) -> None:
        from ..periods.profiles import operational_day

        first = operational_day(period.start, period.profile)
        last = operational_day(period.end - timedelta(microseconds=1), period.profile)
        r = self.convention.resolution
        boundaries = {first, last}
        for record in self.registry.ledger.records:
            if record.entity_id == r.entity_id:
                boundaries.update(
                    day
                    for day in (record.valid_from, record.valid_to)
                    if day is not None and first <= day <= last
                )
        expected = tuple(record.record_id for record in r.records)
        for day in sorted(boundaries):
            if (
                tuple(
                    record.record_id
                    for record in self._dated(day).convention.resolution.records
                )
                != expected
            ):
                raise HistoricalDataUnavailableError(
                    "Operational convention changes within this period; resolve explicit subperiods."
                )

    def get_observation_period(
        self, value, *, operation: str, on_date: date, reference_timestamp: UTCTimestamp
    ):
        """Use the pricing-period engine with a declared profile, never delivery-day assumptions."""
        from ..periods.resolution import resolve_pricing_period
        from ..periods.types import PricingPeriodProfile

        current = self._dated(on_date)
        rule = current.convention.operations.get(operation)
        if rule is None or rule["kind"] != "period":
            raise MissingReferenceDataError(
                "Declare a period profile for this observation operation."
            )
        profile_data = _profile_parameters(rule)
        r = current.convention.resolution
        source = r.records[-1]
        profile = PricingPeriodProfile(
            r.entity_id + ":" + operation,
            current.convention.timezone,
            published_at=source.public_from(),
            recorded_at=source.recorded_at,
            effective_from=source.valid_from,
            effective_to=source.valid_to,
            version=source.version,
            verification_status=source.verification_status,
            is_projected=r.is_projected,
            provenance=current.convention.provenance,
            knowledge_basis=r.knowledge,
            **profile_data,
        )
        period = resolve_pricing_period(
            value,
            reference_timestamp=reference_timestamp,
            as_of=r.as_of,
            profile=profile,
            strict=False,
            allow_projected=self.allow_projected,
        )
        current._assert_period_convention(period)
        return PhysicalEvent(
            f"{r.entity_id}:{quote(operation, safe='')}:{on_date.isoformat()}",
            operation,
            on_date,
            period,
            current.convention,
            is_projected=r.is_projected or period.is_projected,
        )

    def get_fixing_schedule(self, period, *, operation: str, on_date: date):
        from ..reference_adapters import resolve_reference_fixing_schedule

        current = self._dated(on_date)
        rule = current.convention.operations.get(operation)
        if rule is None or rule["kind"] != "fixings":
            raise MissingReferenceDataError(
                "Declare a benchmark reference rule for fixing schedules."
            )
        current._assert_period_convention(period)
        r = current.convention.resolution
        result = resolve_reference_fixing_schedule(
            rule["reference_entity_id"],
            period,
            ledger=self.registry.ledger,
            calendar=current._calendar(rule),
            as_of=r.as_of,
            recorded_as_of=r.recorded_as_of,
            knowledge=r.knowledge,
            allow_projected=self.allow_projected,
            minimum_verification=self.minimum_verification,
        )
        return PhysicalEvent(
            f"{r.entity_id}:{quote(operation, safe='')}:{on_date.isoformat()}",
            operation,
            on_date,
            result,
            current.convention,
            is_projected=r.is_projected or result.is_projected,
        )


__all__ = (
    "PhysicalDeliveryWindow",
    "PhysicalEvent",
    "PhysicalMarketCalendar",
    "PhysicalMarketConvention",
    "PhysicalMarketRegistry",
    "PhysicalSchedule",
    "market_rule_id",
)
