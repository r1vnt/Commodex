"""Core immutable types and enums for physical delivery lifecycles (Section 10).

Reuses Core Conventions physical delivery mechanisms and quantity tolerance
models, and delegates dimensional quantity conversion to Core Units.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from ....core.conventions.delivery import (
    DeliveryToleranceConvention,
    PhysicalDeliveryMechanism,
)
from ....core.units.conversions import convert as units_convert
from ....core.units.registry import Q_
from ...specifications.identifiers import InstrumentId, SpecificationVersion, _Identifier, _text
from ..types import (
    LifecycleMetadata,
    TemporalPoint,
    _freeze_mapping,
    _opt_text,
    _temporal_point,
    _utc_instant,
)

__all__ = (
    "DeliveryId",
    "TrancheId",
    "DeliveryMode",
    "DeliveryLifecycleStatus",
    "DeliveryMilestoneType",
    "DeliveryRecord",
    "DeliveryObligationState",
    "convert_delivery_quantity",
)


class DeliveryId(_Identifier):
    """Unique identifier for an individual physical delivery record."""

    __slots__ = ()


class TrancheId(_Identifier):
    """Unique identifier for a scheduled physical delivery tranche."""

    __slots__ = ()


class DeliveryMode(StrEnum):
    """Fundamental physical delivery pattern."""

    DISCRETE = "discrete"
    CONTINUOUS = "continuous"
    ENTITLEMENT = "entitlement"


class DeliveryLifecycleStatus(StrEnum):
    """Operational and contractual status of a physical delivery obligation."""

    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    PARTIAL = "partial"
    PENDING_CONFIRMATION = "pending_confirmation"
    ACCEPTED = "accepted"
    PARTIALLY_ACCEPTED = "partially_accepted"
    REJECTED = "rejected"
    SHORTFALL = "shortfall"
    EXCESS = "excess"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class DeliveryMilestoneType(StrEnum):
    """All 18 physical delivery lifecycle event types (Section 10.2)."""

    FIRST_DELIVERY_DATE = "first_delivery_date"
    LAST_DELIVERY_DATE = "last_delivery_date"
    DELIVERY_COMMENCEMENT = "delivery_commencement"
    DELIVERY_TRANCHE = "delivery_tranche"
    PARTIAL_DELIVERY = "partial_delivery"
    LOADING_COMMENCEMENT = "loading_commencement"
    LOADING_COMPLETION = "loading_completion"
    DISCHARGE_COMMENCEMENT = "discharge_commencement"
    DISCHARGE_COMPLETION = "discharge_completion"
    INSPECTION = "inspection"
    ASSAY = "assay"
    QUANTITY_CONFIRMATION = "quantity_confirmation"
    QUALITY_CONFIRMATION = "quality_confirmation"
    TITLE_TRANSFER = "title_transfer"
    RISK_TRANSFER = "risk_transfer"
    DELIVERY_ACCEPTANCE = "delivery_acceptance"
    DELIVERY_REJECTION = "delivery_rejection"
    DELIVERY_COMPLETION = "delivery_completion"


def _dec(value: object, name: str, *, allow_zero: bool = True) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    res = Decimal(value) if isinstance(value, int) else value
    if not res.is_finite():
        raise ValueError(f"{name} must be finite")
    if res < 0 or (not allow_zero and res == 0):
        raise ValueError(f"{name} must be {'non-negative' if allow_zero else 'positive'}")
    return res


def convert_delivery_quantity(
    amount: Decimal | int,
    source_unit: str,
    target_unit: str,
) -> Decimal:
    """Convert a physical delivery quantity across dimensionally compatible units via Core Units."""
    dec = _dec(amount, "amount", allow_zero=True)
    src = _text(source_unit, "source_unit")
    dst = _text(target_unit, "target_unit")
    if src.lower() == dst.lower():
        return dec
    converted = units_convert(Q_(dec, src), dst)
    return Decimal(str(converted.magnitude))


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryRecord:
    """Immutable record for one discrete shipment, continuous flow slice, or entitlement transfer."""

    delivery_id: DeliveryId
    instrument_id: InstrumentId
    quantity: Decimal
    quantity_unit: str
    delivered_at: TemporalPoint
    delivery_location: str
    mechanism: PhysicalDeliveryMechanism | str = PhysicalDeliveryMechanism.PIPELINE_DELIVERY
    delivery_period: DateRange | DeliveryPeriod | None = None
    tranche_id: TrancheId | None = None
    accepted_quantity: Decimal | None = None
    rejected_quantity: Decimal = Decimal("0")
    grade_id: str | None = None
    status: DeliveryLifecycleStatus = DeliveryLifecycleStatus.PENDING_CONFIRMATION
    document_references: tuple[str, ...] = ()
    supersedes_delivery_id: DeliveryId | None = None
    source_id: str | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    metadata: LifecycleMetadata | None = None
    payload: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        did = DeliveryId(self.delivery_id)
        object.__setattr__(self, "delivery_id", did)
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        qty = _dec(self.quantity, "quantity", allow_zero=False)
        object.__setattr__(self, "quantity", qty)
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        dt = _temporal_point(self.delivered_at, "delivered_at")
        if dt is None:
            raise ValueError("delivered_at is required")
        object.__setattr__(self, "delivered_at", dt)
        object.__setattr__(self, "delivery_location", _text(self.delivery_location, "delivery_location"))
        if not isinstance(self.mechanism, PhysicalDeliveryMechanism):
            try:
                object.__setattr__(self, "mechanism", PhysicalDeliveryMechanism(str(self.mechanism)))
            except ValueError:
                object.__setattr__(self, "mechanism", _text(str(self.mechanism), "mechanism"))
        if self.delivery_period is not None and not isinstance(self.delivery_period, (DateRange, DeliveryPeriod)):
            raise TypeError("delivery_period must be a DateRange or DeliveryPeriod")
        if self.tranche_id is not None:
            object.__setattr__(self, "tranche_id", TrancheId(self.tranche_id))
        acc = _dec(self.accepted_quantity, "accepted_quantity") if self.accepted_quantity is not None else None
        rej = _dec(self.rejected_quantity, "rejected_quantity")
        if acc is not None and acc + rej > qty:
            raise ValueError("accepted_quantity + rejected_quantity cannot exceed delivered quantity")
        if rej > qty:
            raise ValueError("rejected_quantity cannot exceed delivered quantity")
        object.__setattr__(self, "accepted_quantity", acc)
        object.__setattr__(self, "rejected_quantity", rej)
        object.__setattr__(self, "grade_id", _opt_text(self.grade_id, "grade_id"))
        object.__setattr__(self, "status", DeliveryLifecycleStatus(self.status))
        if isinstance(self.document_references, (str, bytes)):
            raise TypeError("document_references must be a collection of strings")
        object.__setattr__(
            self,
            "document_references",
            tuple(_text(d, "document_reference") for d in self.document_references),
        )
        if self.supersedes_delivery_id is not None:
            sup = DeliveryId(self.supersedes_delivery_id)
            if sup == did:
                raise ValueError("DeliveryRecord cannot supersede itself")
            object.__setattr__(self, "supersedes_delivery_id", sup)
        object.__setattr__(self, "source_id", _opt_text(self.source_id, "source_id"))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")
        object.__setattr__(self, "payload", _freeze_mapping(self.payload, "payload"))


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryObligationState:
    """Immutable cumulative state of a physical commodity delivery obligation."""

    obligation_id: str
    instrument_id: InstrumentId
    contracted_quantity: Decimal
    quantity_unit: str
    mode: DeliveryMode = DeliveryMode.DISCRETE
    mechanism: PhysicalDeliveryMechanism | str = PhysicalDeliveryMechanism.PIPELINE_DELIVERY
    delivery_locations: tuple[str, ...] = ()
    delivery_periods: tuple[DateRange | DeliveryPeriod, ...] = ()
    tolerance: DeliveryToleranceConvention | None = None
    records: tuple[DeliveryRecord, ...] = ()
    status: DeliveryLifecycleStatus = DeliveryLifecycleStatus.SCHEDULED
    first_delivery_date: date | None = None
    last_delivery_date: date | None = None
    started_at: TemporalPoint | None = None
    ended_at: TemporalPoint | None = None
    completed_at: TemporalPoint | None = None
    quantity_confirmed: bool = False
    quality_confirmed: bool = False
    title_transferred: bool = False
    risk_transferred: bool = False
    entitlement_transferred: bool = False
    specification_version: SpecificationVersion | None = None
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "contracted_quantity", _dec(self.contracted_quantity, "contracted_quantity", allow_zero=False))
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "mode", DeliveryMode(self.mode))
        if not isinstance(self.mechanism, PhysicalDeliveryMechanism):
            try:
                object.__setattr__(self, "mechanism", PhysicalDeliveryMechanism(str(self.mechanism)))
            except ValueError:
                object.__setattr__(self, "mechanism", _text(str(self.mechanism), "mechanism"))
        object.__setattr__(self, "delivery_locations", tuple(_text(loc, "delivery_location") for loc in self.delivery_locations))
        periods = tuple(self.delivery_periods)
        if any(not isinstance(p, (DateRange, DeliveryPeriod)) for p in periods):
            raise TypeError("delivery_periods must contain DateRange or DeliveryPeriod instances")
        object.__setattr__(self, "delivery_periods", periods)
        if self.tolerance is not None and not isinstance(self.tolerance, DeliveryToleranceConvention):
            raise TypeError("tolerance must be a DeliveryToleranceConvention or None")
        recs = tuple(self.records)
        if any(not isinstance(r, DeliveryRecord) for r in recs):
            raise TypeError("records must contain DeliveryRecord instances")
        object.__setattr__(self, "records", recs)
        object.__setattr__(self, "status", DeliveryLifecycleStatus(self.status))
        for attr in ("first_delivery_date", "last_delivery_date"):
            val = getattr(self, attr)
            if val is not None and type(val) is not date:
                raise TypeError(f"{attr} must be an exact civil date")
        for attr in ("started_at", "ended_at", "completed_at"):
            object.__setattr__(self, attr, _temporal_point(getattr(self, attr), attr))
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", SpecificationVersion(self.specification_version))
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")

    def active_records(self) -> tuple[DeliveryRecord, ...]:
        """Return delivery records excluding superseded originals and cancelled deliveries."""
        superseded_ids = {r.supersedes_delivery_id for r in self.records if r.supersedes_delivery_id is not None}
        return tuple(
            r
            for r in self.records
            if r.delivery_id not in superseded_ids and r.status is not DeliveryLifecycleStatus.CANCELLED
        )
