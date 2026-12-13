"""Core immutable types, enums, and progress models for fixing lifecycles (Section 12).

Reuses Core Conventions fixing, averaging, and benchmark correction models
rather than duplicating benchmark aggregation mathematics inside Lifecycle.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.benchmarks.corrections import BenchmarkCorrectionPolicy
from ....core.conventions.settlement.averaging import (
    AveragingConvention,
    AveragingObservation,
    AveragingResult,
)
from ....core.conventions.settlement.fixing import (
    FixingConvention,
    FixingObservation,
    FixingStatus,
)
from ...specifications.identifiers import InstrumentId, _Identifier, _text
from ..types import (
    LifecycleEvent,
    LifecycleMetadata,
    TemporalPoint,
    _freeze_mapping,
    _opt_text,
    _temporal_point,
    _utc_instant,
)

__all__ = (
    "FixingId",
    "PricingWindowId",
    "FixingEventKind",
    "FixingSlotStatus",
    "PriceDeterminationStatus",
    "ScheduledFixingSlot",
    "ObservedFixingRecord",
    "FixingProgress",
    "DeterminedPriceRecord",
    "FixingState",
    "FixingActionResult",
)


class FixingId(_Identifier):
    """Unique identifier for a scheduled fixing slot."""

    __slots__ = ()


class PricingWindowId(_Identifier):
    """Unique identifier for a contractual pricing window."""

    __slots__ = ()


class FixingEventKind(StrEnum):
    """All 11 fixing lifecycle events defined in Section 12.2."""

    PRICING_WINDOW_OPEN = "pricing_window_open"
    SCHEDULED_FIXING = "scheduled_fixing"
    OBSERVATION_RECEIVED = "observation_received"
    BENCHMARK_PUBLICATION = "benchmark_publication"
    FIXING_ACCEPTED = "fixing_accepted"
    FIXING_REJECTED = "fixing_rejected"
    MISSING_FIXING = "missing_fixing"
    FIXING_CORRECTION = "fixing_correction"
    PRICING_WINDOW_CLOSE = "pricing_window_close"
    PRICE_DETERMINED = "price_determined"
    FINAL_PRICE_CONFIRMED = "final_price_confirmed"


class FixingSlotStatus(StrEnum):
    """Operational lifecycle status of a single scheduled fixing slot or observation."""

    SCHEDULED = "scheduled"
    RECEIVED = "received"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    MISSING = "missing"
    DISRUPTED = "disrupted"
    CORRECTED = "corrected"


class PriceDeterminationStatus(StrEnum):
    """Progression of contractual price determination."""

    UNDETERMINED = "undetermined"
    PROVISIONAL = "provisional"
    DETERMINED = "determined"
    FINALISED = "finalised"


def _dec(value: object, name: str, *, allow_negative: bool = True) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    res = Decimal(value) if isinstance(value, int) else value
    if not res.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and res < 0:
        raise ValueError(f"{name} cannot be negative")
    return res


def _opt_nonneg_dec(value: object, name: str) -> Decimal | None:
    if value is None:
        return None
    return _dec(value, name, allow_negative=False)


def _exact_nonneg_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int")
    if value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduledFixingSlot:
    """Single expected benchmark fixing date within an instrument's pricing schedule."""

    fixing_id: FixingId
    instrument_id: InstrumentId
    benchmark_id: str
    fixing_date: date
    sequence_number: int = 1
    status: FixingSlotStatus = FixingSlotStatus.SCHEDULED
    scheduled_at: TemporalPoint | None = None
    postponed_to_date: date | None = None
    substitute_benchmark_id: str | None = None
    calendar_id: str | None = None
    disruption_reason: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "fixing_id", FixingId(self.fixing_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        if type(self.fixing_date) is not date:
            raise TypeError("fixing_date must be an exact date")
        if isinstance(self.sequence_number, bool) or not isinstance(self.sequence_number, int) or self.sequence_number < 1:
            raise ValueError("sequence_number must be an integer >= 1")
        object.__setattr__(self, "status", FixingSlotStatus(self.status))
        sched = (
            _temporal_point(self.scheduled_at, "scheduled_at")
            if self.scheduled_at is not None
            else self.fixing_date
        )
        object.__setattr__(self, "scheduled_at", sched)
        if self.postponed_to_date is not None and type(self.postponed_to_date) is not date:
            raise TypeError("postponed_to_date must be an exact date")
        object.__setattr__(
            self,
            "substitute_benchmark_id",
            _opt_text(self.substitute_benchmark_id, "substitute_benchmark_id"),
        )
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(
            self, "disruption_reason", _opt_text(self.disruption_reason, "disruption_reason")
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedFixingRecord:
    """Immutable externally supplied benchmark observation (supports negative prices)."""

    observation_id: str
    fixing_id: FixingId
    instrument_id: InstrumentId
    benchmark_id: str
    fixing_date: date
    price: Decimal
    received_at: TemporalPoint
    source_id: str
    fixing_status: FixingStatus = FixingStatus.FINAL
    slot_status: FixingSlotStatus = FixingSlotStatus.RECEIVED
    published_at: UTCTimestamp | None = None
    publication_date: date | None = None
    revision: int = 1
    supersedes_observation_id: str | None = None
    currency: str | None = None
    price_unit: str | None = None
    quantity: Decimal | None = None
    volume: Decimal | None = None
    delivery_hours: Decimal | None = None
    rejection_reason: str | None = None
    evidence_reference: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "fixing_id", FixingId(self.fixing_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        if type(self.fixing_date) is not date:
            raise TypeError("fixing_date must be an exact date")
        # Negative commodity prices are explicitly permitted
        object.__setattr__(self, "price", _dec(self.price, "price", allow_negative=True))
        rec_at = _temporal_point(self.received_at, "received_at")
        if rec_at is None:
            raise ValueError("received_at is required")
        object.__setattr__(self, "received_at", rec_at)
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "fixing_status", FixingStatus(self.fixing_status))
        object.__setattr__(self, "slot_status", FixingSlotStatus(self.slot_status))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        if self.publication_date is not None and type(self.publication_date) is not date:
            raise TypeError("publication_date must be an exact date")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 1:
            raise ValueError("revision must be an integer >= 1")
        sup = _opt_text(self.supersedes_observation_id, "supersedes_observation_id")
        if sup is not None and sup == self.observation_id:
            raise ValueError("Observation cannot supersede itself")
        object.__setattr__(self, "supersedes_observation_id", sup)
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "quantity", _opt_nonneg_dec(self.quantity, "quantity"))
        object.__setattr__(self, "volume", _opt_nonneg_dec(self.volume, "volume"))
        object.__setattr__(
            self, "delivery_hours", _opt_nonneg_dec(self.delivery_hours, "delivery_hours")
        )
        object.__setattr__(
            self, "rejection_reason", _opt_text(self.rejection_reason, "rejection_reason")
        )
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))

    def to_averaging_observation(self) -> AveragingObservation:
        """Convert this record into a Core Conventions :class:`AveragingObservation`."""
        return AveragingObservation(
            price=self.price,
            observation_date=self.fixing_date,
            quantity=self.quantity,
            volume=self.volume,
            delivery_hours=self.delivery_hours,
            eligible=self.slot_status is FixingSlotStatus.ACCEPTED,
            source=self.source_id,
        )

    def to_core_fixing_observation(self) -> FixingObservation:
        """Convert this record into a Core Conventions :class:`FixingObservation`."""
        return FixingObservation(
            benchmark_id=self.benchmark_id,
            fixing_date=self.fixing_date,
            price=self.price,
            status=self.fixing_status,
            published_at=self.published_at.value if self.published_at is not None else None,
            publication_date=self.publication_date,
            revision=self.revision - 1,
            currency=self.currency,
            price_unit=self.price_unit,
            source=self.source_id,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingProgress:
    """Observation progress summary for a scheduled fixing series (Section 12.3)."""

    expected_fixings: int
    received_fixings: int
    accepted_fixings: int
    outstanding_fixings: int
    rejected_fixings: int
    missing_fixings: int = 0
    disrupted_fixings: int = 0
    require_replacement_for_rejected: bool = False

    def __post_init__(self) -> None:
        for attr in (
            "expected_fixings",
            "received_fixings",
            "accepted_fixings",
            "outstanding_fixings",
            "rejected_fixings",
            "missing_fixings",
            "disrupted_fixings",
        ):
            _exact_nonneg_int(getattr(self, attr), attr)
        if type(self.require_replacement_for_rejected) is not bool:
            raise TypeError("require_replacement_for_rejected must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class DeterminedPriceRecord:
    """Result of resolving/aggregating eligible fixings via Core Conventions."""

    price: Decimal
    status: PriceDeterminationStatus
    benchmark_id: str
    determined_at: TemporalPoint
    observation_count: int
    source_id: str
    unrounded_price: Decimal | None = None
    currency: str | None = None
    price_unit: str | None = None
    is_provisional: bool = False
    averaging_result: AveragingResult | None = None
    evidence_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", _dec(self.price, "price", allow_negative=True))
        if self.unrounded_price is not None:
            object.__setattr__(
                self,
                "unrounded_price",
                _dec(self.unrounded_price, "unrounded_price", allow_negative=True),
            )
        object.__setattr__(self, "status", PriceDeterminationStatus(self.status))
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        at = _temporal_point(self.determined_at, "determined_at")
        if at is None:
            raise ValueError("determined_at is required")
        object.__setattr__(self, "determined_at", at)
        _exact_nonneg_int(self.observation_count, "observation_count")
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        if type(self.is_provisional) is not bool:
            raise TypeError("is_provisional must be a bool")
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingState:
    """Immutable aggregate fixing & price-determination lifecycle state."""

    instrument_id: InstrumentId
    benchmark_id: str
    currency: str | None = None
    price_unit: str | None = None
    fixing_convention: FixingConvention | None = None
    averaging_convention: AveragingConvention | None = None
    correction_policy: BenchmarkCorrectionPolicy | None = None
    require_replacement_for_rejected: bool = False
    window_open: bool = False
    window_closed: bool = False
    scheduled_fixings: tuple[ScheduledFixingSlot, ...] = ()
    observations: tuple[ObservedFixingRecord, ...] = ()
    determined_prices: tuple[DeterminedPriceRecord, ...] = ()
    final_price: DeterminedPriceRecord | None = None
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        if self.fixing_convention is not None and not isinstance(
            self.fixing_convention, FixingConvention
        ):
            raise TypeError("fixing_convention must be a FixingConvention")
        if self.averaging_convention is not None and not isinstance(
            self.averaging_convention, AveragingConvention
        ):
            raise TypeError("averaging_convention must be an AveragingConvention")
        if self.correction_policy is not None and not isinstance(
            self.correction_policy, BenchmarkCorrectionPolicy
        ):
            raise TypeError("correction_policy must be a BenchmarkCorrectionPolicy")
        for flag in ("require_replacement_for_rejected", "window_open", "window_closed"):
            if type(getattr(self, flag)) is not bool:
                raise TypeError(f"{flag} must be a bool")
        slots = tuple(self.scheduled_fixings)
        for s in slots:
            if not isinstance(s, ScheduledFixingSlot):
                raise TypeError("scheduled_fixings must contain ScheduledFixingSlot instances")
        object.__setattr__(self, "scheduled_fixings", slots)
        obs = tuple(self.observations)
        for o in obs:
            if not isinstance(o, ObservedFixingRecord):
                raise TypeError("observations must contain ObservedFixingRecord instances")
        object.__setattr__(self, "observations", obs)
        det = tuple(self.determined_prices)
        for d in det:
            if not isinstance(d, DeterminedPriceRecord):
                raise TypeError("determined_prices must contain DeterminedPriceRecord instances")
        object.__setattr__(self, "determined_prices", det)
        if self.final_price is not None and not isinstance(self.final_price, DeterminedPriceRecord):
            raise TypeError("final_price must be a DeterminedPriceRecord")
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata")

    def get_slot(self, fixing_id: FixingId | str) -> ScheduledFixingSlot | None:
        target = FixingId(fixing_id)
        for s in self.scheduled_fixings:
            if s.fixing_id == target:
                return s
        return None

    def get_slot_by_date(self, fixing_date: date) -> ScheduledFixingSlot | None:
        for s in self.scheduled_fixings:
            if s.fixing_date == fixing_date or s.postponed_to_date == fixing_date:
                return s
        return None

    def get_observation(self, observation_id: str) -> ObservedFixingRecord | None:
        for o in self.observations:
            if o.observation_id == observation_id:
                return o
        return None

    def active_observations(self) -> tuple[ObservedFixingRecord, ...]:
        """Return observations not superseded by a subsequent correction."""
        superseded = {
            o.supersedes_observation_id
            for o in self.observations
            if o.supersedes_observation_id is not None
        }
        return tuple(o for o in self.observations if o.observation_id not in superseded)

    def latest_observation_for_slot(self, fixing_id: FixingId | str) -> ObservedFixingRecord | None:
        target = FixingId(fixing_id)
        for o in reversed(self.active_observations()):
            if o.fixing_id == target:
                return o
        return None

    def latest_determined_price(self) -> DeterminedPriceRecord | None:
        if self.final_price is not None:
            return self.final_price
        return self.determined_prices[-1] if self.determined_prices else None


@dataclass(frozen=True, slots=True)
class FixingActionResult:
    """Updated immutable :class:`FixingState` paired with its emitted :class:`LifecycleEvent`."""

    state: FixingState
    event: LifecycleEvent
