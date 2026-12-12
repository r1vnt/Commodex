"""Independent atomic registries for market identities and calendar assignments."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from hashlib import sha256
from threading import RLock
from types import MappingProxyType

from ..enums import CalendarStatus, VerificationStatus
from ..exceptions import CalendarDataError
from ..registry import CalendarRegistry
from .types import (
    CalendarAssignment,
    CommodityMarketMapping,
    MarketDefinition,
    ProductDefinition,
    civil,
    stamp,
)


class MarketCalendarError(CalendarDataError, ValueError):
    """Domain market-calendar error retaining structured diagnostic metadata."""


class MissingMarketCalendarError(MarketCalendarError):
    """Missing, unverified, or out-of-coverage market calendar reference."""


class UnknownTradingPermissionError(MarketCalendarError):
    """Unresolved trading permission or session state for a market query."""


def select_record(records, day, as_of, *, strict=True, recorded_as_of=None):
    """Effective time plus publication/system availability; no clock inference."""
    civil(day)
    cutoff, recorded = stamp(as_of), stamp(recorded_as_of) or stamp(as_of)
    candidates = []
    for item in records:
        meta = item.metadata
        if meta is None:
            continue
        if (
            not meta.effective_from <= day
            or meta.effective_to is not None
            and day >= meta.effective_to
        ):
            continue
        if cutoff is not None and (
            meta.published_at is None
            and strict
            or meta.published_at is not None
            and meta.published_at > cutoff
        ):
            continue
        if (
            recorded is not None
            and meta.recorded_at is not None
            and meta.recorded_at > recorded
        ):
            continue
        if (
            recorded_as_of is not None
            and meta.superseded_at is not None
            and meta.superseded_at <= recorded
        ):
            continue
        candidates.append(item)
    if not candidates:
        raise MissingMarketCalendarError(
            "No effective market record is available at the selected information cutoff.",
            requested_date=day,
            details={
                "as_of": None if cutoff is None else cutoff.isoformat(),
                "recorded_as_of": None if recorded is None else recorded.isoformat(),
                "strict": strict,
            },
        )

    def rank(item):
        meta = item.metadata
        return (
            "" if meta.published_at is None else meta.published_at.isoformat(),
            "" if meta.recorded_at is None else meta.recorded_at.isoformat(),
            meta.effective_from,
        )

    top = max(map(rank, candidates))
    winners = [item for item in candidates if rank(item) == top]
    if len(winners) != 1:
        raise MarketCalendarError(
            "Conflicting equally ranked market records require explicit resolution.",
            requested_date=day,
            details={"candidate_count": len(winners)},
        )
    if winners[0].metadata.projection_status == CalendarStatus.WITHDRAWN:
        raise MissingMarketCalendarError(
            "The effective market record has been withdrawn.",
            requested_date=day,
            version=winners[0].metadata.calendar_version,
            details={"source_id": winners[0].metadata.source_id},
        )
    return winners[0]


def require_reference(
    meta, day, as_of, strict, *, knowledge="system", recorded_as_of=None
):
    civil(day)
    cutoff = stamp(as_of)
    if knowledge not in ("public", "system"):
        raise ValueError("Select public knowledge or system replay.")
    recorded = stamp(recorded_as_of)
    if recorded is None and knowledge == "system":
        recorded = cutoff
    if (
        cutoff is not None
        and meta.published_at is not None
        and meta.published_at > cutoff
        or recorded is not None
        and meta.recorded_at is not None
        and meta.recorded_at > recorded
    ):
        raise MissingMarketCalendarError(
            "Reference data was unavailable at the requested cutoff."
        )
    if strict:
        policy_details = {
            "source_id": meta.source_id,
            "verification_status": meta.verification_status.value,
            "verification_policy": "strict",
            "coverage_start": (
                None if meta.coverage_start is None else meta.coverage_start.isoformat()
            ),
            "coverage_end": (
                None if meta.coverage_end is None else meta.coverage_end.isoformat()
            ),
        }
        if cutoff is None:
            raise MissingMarketCalendarError(
                "Strict market schedules require an explicit as_of timestamp.",
                requested_date=day,
                version=meta.calendar_version,
                details=policy_details,
            )
        if meta.published_at is None or meta.recorded_at is None:
            raise MissingMarketCalendarError(
                "Strict market schedules require publication and recorded timestamps.",
                requested_date=day,
                version=meta.calendar_version,
                details=policy_details,
            )
        if meta.projection_status not in (
            CalendarStatus.CONFIRMED,
            CalendarStatus.REVISED,
        ):
            raise MissingMarketCalendarError(
                "Schedule is unconfirmed/projected.",
                requested_date=day,
                version=meta.calendar_version,
                details=policy_details,
            )
        if meta.verification_status not in (
            VerificationStatus.INDEPENDENTLY_VERIFIED,
            VerificationStatus.OFFICIAL_REFERENCE_VERIFIED,
            VerificationStatus.OFFICIALLY_VERIFIED,
        ):
            raise MissingMarketCalendarError(
                "Schedule reference data is not independently verified.",
                requested_date=day,
                version=meta.calendar_version,
                details=policy_details,
            )
        if meta.source_content_hash is None or meta.source_url is None:
            raise MissingMarketCalendarError(
                "Strict schedule references require source attribution and a content checksum.",
                requested_date=day,
                version=meta.calendar_version,
                details=policy_details,
            )
        if (
            meta.coverage_start is None
            or not meta.coverage_start <= day < meta.coverage_end
        ):
            raise MissingMarketCalendarError(
                "Date lies outside declared verified schedule coverage.",
                requested_date=day,
                version=meta.calendar_version,
                details=policy_details,
            )


def visible_operational_records(records, as_of, *, identity):
    """Select event/window revisions before filtering their rescheduled times."""
    cutoff, groups = stamp(as_of), {}
    for record in records:
        meta = record.metadata
        publication = (
            record.provenance.published_at
            if meta is None
            else meta.published_at or record.provenance.published_at
        )
        recorded = None if meta is None else meta.recorded_at
        if cutoff is not None and (
            publication is not None
            and publication > cutoff
            or recorded is not None
            and recorded > cutoff
        ):
            continue
        rank = (
            "" if publication is None else publication.isoformat(),
            "" if recorded is None else recorded.isoformat(),
        )
        key = getattr(record, identity)
        if key not in groups or rank > groups[key][0]:
            groups[key] = (rank, record)
        elif rank == groups[key][0] and record != groups[key][1]:
            raise MarketCalendarError(
                "Equally ranked operational event revisions conflict."
            )
    return tuple(
        record
        for _, record in groups.values()
        if record.status != CalendarStatus.WITHDRAWN
        and (
            record.metadata is None
            or record.metadata.projection_status != CalendarStatus.WITHDRAWN
        )
    )


@dataclass(frozen=True, slots=True)
class MarketRegistrySnapshot:
    markets: tuple[MarketDefinition, ...]
    products: tuple[ProductDefinition, ...]
    assignments: tuple[CalendarAssignment, ...]
    mappings: tuple[CommodityMarketMapping, ...]
    calendars: object
    activities: tuple = ()
    events: tuple = ()
    assessments: tuple = ()
    gate_rules: tuple = ()
    unit_classifications: Mapping = None
    mics: tuple = ()
    relative_templates: tuple = ()

    def __post_init__(self):
        for name in (
            "markets",
            "products",
            "assignments",
            "mappings",
            "activities",
            "events",
            "assessments",
            "gate_rules",
            "mics",
            "relative_templates",
        ):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        object.__setattr__(
            self,
            "unit_classifications",
            MappingProxyType(dict(self.unit_classifications or {})),
        )
        object.__setattr__(self, "calendars", self.calendars.snapshot())

    def snapshot(self):
        return self


class MarketRegistry:
    def __init__(self, *, calendars=None):
        self._lock = RLock()
        self._state = MarketRegistrySnapshot(
            (), (), (), (), CalendarRegistry() if calendars is None else calendars
        )

    def snapshot(self):
        with self._lock:
            return self._state

    @classmethod
    def from_snapshot(cls, value):
        if not isinstance(value, MarketRegistrySnapshot):
            raise TypeError("Expected MarketRegistrySnapshot.")
        from .validation import validate_market_registry

        validate_market_registry(value)
        result = cls(calendars=value.calendars)
        result._state = value
        return result

    def register_many(self, records):
        """Validate all rows before publishing any table changes."""
        records = tuple(records)
        if len(records) > 100000:
            raise MarketCalendarError("Registration batch exceeds resource limits.")
        from .identifiers import MICRecord
        from .session_templates import RelativeSessionTemplate
        from .types import (
            ActivityWindow,
            AssessmentSchedule,
            GateClosureRule,
            SessionEvent,
        )

        routes = {
            MarketDefinition: ("markets", "market_id"),
            ProductDefinition: ("products", "product_id"),
            CalendarAssignment: ("assignments", "assignment_id"),
            CommodityMarketMapping: ("mappings", "mapping_id"),
            ActivityWindow: ("activities", "activity_id"),
            SessionEvent: ("events", "event_id"),
            AssessmentSchedule: ("assessments", "assessment_id"),
            GateClosureRule: ("gate_rules", "rule_id"),
            MICRecord: ("mics", "mic"),
            RelativeSessionTemplate: ("relative_templates", "template_id"),
        }
        with self._lock:
            changes = {}
            for record in records:
                if type(record) not in routes:
                    raise TypeError("Unsupported market record type.")
                table, identity = routes[type(record)]
                values = changes.setdefault(table, list(getattr(self._state, table)))

                def key(item, identity=identity):
                    meta = getattr(item, "metadata", None)
                    return (
                        getattr(item, identity),
                        None if meta is None else meta.calendar_version,
                        getattr(getattr(item, "provenance", None), "published_at", None)
                        if meta is None
                        else meta.published_at,
                        None if meta is None else meta.effective_from,
                    )

                if any(key(item) == key(record) for item in values):
                    raise MarketCalendarError(
                        "Duplicate market record/version/publication."
                    )
                if isinstance(record, CalendarAssignment) and any(
                    item.assignment_id == record.assignment_id
                    and (item.target_type, item.target_id, item.activity)
                    != (record.target_type, record.target_id, record.activity)
                    for item in values
                ):
                    raise MarketCalendarError(
                        "Assignment identity/scope must remain stable; retire and register a new identity for scope transfers."
                    )
                if isinstance(record, CommodityMarketMapping) and any(
                    item.mapping_id == record.mapping_id
                    and item.commodity_id != record.commodity_id
                    for item in values
                ):
                    raise MarketCalendarError(
                        "Commodity mapping identity must retain its referenced commodity."
                    )
                values.append(record)
            state = replace(
                self._state, **{key: tuple(value) for key, value in changes.items()}
            )
            identifiers = {record.market_id for record in state.markets}
            if any(item.market_id not in identifiers for item in state.products):
                raise MarketCalendarError("Product references an unknown market.")
            if any(
                item.market_id is not None and item.market_id not in identifiers
                for item in state.mappings
            ):
                raise MarketCalendarError(
                    "Commodity mapping references an unknown market."
                )
            mics = {item.mic for item in state.mics}
            if any(
                mic is not None and mic not in mics
                for item in state.markets
                for mic in (item.operating_mic, item.segment_mic)
            ):
                raise MarketCalendarError(
                    "MIC mapping requires an explicitly imported official catalogue record."
                )
            for market in state.markets:
                if market.operating_mic is not None and not any(
                    row.mic == market.operating_mic and row.kind == "OPRT"
                    for row in state.mics
                ):
                    raise MarketCalendarError(
                        "Operating MIC must reference an operating-market record."
                    )
                if market.segment_mic is not None and not any(
                    row.mic == market.segment_mic
                    and row.kind == "SGMT"
                    and (
                        market.operating_mic is None
                        or row.operating_mic == market.operating_mic
                    )
                    for row in state.mics
                ):
                    raise MarketCalendarError(
                        "Segment MIC must retain its imported operating-market relationship."
                    )
            self._state = state
        return records

    def register(self, record):
        return self.register_many((record,))[0]

    def register_calendar(self, definition, **options):
        with self._lock:
            calendars = self._state.calendars.clone()
            registration = calendars.register_calendar(definition, **options)
            self._state = replace(self._state, calendars=calendars)
            return registration

    def classify_unit(self, identifier, classification):
        self.classify_units(((identifier, classification),))

    def classify_units(self, classifications):
        # Unit IDs retain the units registry's original case and spelling;
        # they are references, not a second canonical commodity namespace.
        records = tuple(classifications)
        if len(records) > 100000:
            raise MarketCalendarError(
                "Unit classification batch exceeds resource limits."
            )
        with self._lock:
            values = dict(self._state.unit_classifications)
            for identifier, classification in records:
                if (
                    type(identifier) is not str
                    or not identifier.strip()
                    or len(identifier) > 256
                ):
                    raise MarketCalendarError(
                        "Unit references require a bounded, nonempty native identifier."
                    )
                if classification not in {
                    "commodity",
                    "environmental_instrument",
                    "measurement_unit",
                    "analytical_property",
                }:
                    raise MarketCalendarError(
                        "Unknown units-infrastructure classification."
                    )
                if identifier in values and values[identifier] != classification:
                    raise MarketCalendarError(
                        "Conflicting unit/commodity classification."
                    )
                values[identifier] = classification
            self._state = replace(self._state, unit_classifications=values)

    def registry_hash(self):
        from ..serialisation import dumps

        return sha256(dumps(self.snapshot()).encode()).hexdigest()


def snapshot(registry):
    if not isinstance(registry, (MarketRegistry, MarketRegistrySnapshot)):
        raise TypeError(
            "Supply an explicit MarketRegistry or immutable MarketRegistrySnapshot."
        )
    return registry.snapshot()


def load_market_registry(payload):
    """Load data-only JSON through the package allowlist and validate all links."""
    from ..serialisation import loads

    return MarketRegistry.from_snapshot(loads(payload))


def export_market_registry(registry):
    from ..serialisation import dumps

    return dumps(snapshot(registry))


__all__ = (
    "MarketCalendarError",
    "MarketRegistry",
    "MarketRegistrySnapshot",
    "MissingMarketCalendarError",
    "UnknownTradingPermissionError",
    "export_market_registry",
    "load_market_registry",
    "require_reference",
    "select_record",
    "snapshot",
)
