"""Core immutable types, enums, and 8-date settlement schedule (Section 14).

Models all eight Section 14.2 settlement dates independently (never collapsing
them into a single ``settlement_date`` field) and reuses Core Conventions
typed obligations (:class:`CashObligation`, :class:`PhysicalObligation`,
:class:`SettlementResult`, :class:`SettlementAdjustment`,
:class:`SettlementElection`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.settlement.enums import SettlementEvent, SettlementMethod
from ....core.conventions.settlement.types import (
    CashObligation,
    PhysicalObligation,
    SettlementAdjustment,
    SettlementElection,
    SettlementObligation,
    SettlementResult,
)
from ...specifications.identifiers import InstrumentId, _Identifier, _text
from ..types import (
    LifecycleEvent,
    LifecycleMetadata,
    TemporalPoint,
    _freeze_mapping,
    _opt_text,
    _temporal_point,
)

__all__ = (
    # Core settlement re-exports
    "SettlementMethod",
    "SettlementEvent",
    "SettlementObligation",
    "CashObligation",
    "PhysicalObligation",
    "SettlementResult",
    "SettlementAdjustment",
    "SettlementElection",
    # Lifecycle settlement identifiers & enums
    "SettlementRecordId",
    "SettlementElectionId",
    "SettlementLifecycleEventKind",
    "SettlementLifecycleStatus",
    # Schedule & records
    "SettlementDateSchedule",
    "SettlementPriceReference",
    "SettlementQuantityReference",
    "SettlementElectionRecord",
    "SettlementLifecycleRecord",
    "SettlementState",
    "SettlementActionResult",
)


class SettlementRecordId(_Identifier):
    """Unique identifier for a settlement lifecycle record."""

    __slots__ = ()


class SettlementElectionId(_Identifier):
    """Unique identifier for a contractual settlement election record."""

    __slots__ = ()


class SettlementLifecycleEventKind(StrEnum):
    """All 13 settlement lifecycle events required by Section 14.3."""

    DAILY_VARIATION_SETTLEMENT = "daily_variation_settlement"
    INTRADAY_VARIATION_SETTLEMENT = "intraday_variation_settlement"
    FINAL_VARIATION_SETTLEMENT = "final_variation_settlement"
    PERIODIC_SWAP_SETTLEMENT = "periodic_swap_settlement"
    OPTION_PREMIUM_SETTLEMENT = "option_premium_settlement"
    EXERCISE_GENERATED_SETTLEMENT = "exercise_generated_settlement"
    PHYSICAL_DELIVERY_SETTLEMENT = "physical_delivery_settlement"
    PROVISIONAL_SETTLEMENT = "provisional_settlement"
    CORRECTED_SETTLEMENT = "corrected_settlement"
    TRUE_UP_SETTLEMENT = "true_up_settlement"
    FAILED_SETTLEMENT = "failed_settlement"
    REVERSED_SETTLEMENT = "reversed_settlement"
    SETTLEMENT_CONFIRMATION = "settlement_confirmation"


class SettlementLifecycleStatus(StrEnum):
    """Operational discharge status of a settlement record or instrument settlement."""

    SCHEDULED = "scheduled"
    PENDING_PRICE = "pending_price"
    PENDING_QUANTITY = "pending_quantity"
    CALCULATED = "calculated"
    DUE = "due"
    PROVISIONAL = "provisional"
    CONFIRMED = "confirmed"
    PARTIALLY_SETTLED = "partially_settled"
    COMPLETED = "completed"
    FAILED = "failed"
    REVERSED = "reversed"
    DISPUTED = "disputed"
    SUPERSEDED = "superseded"


def _dec(value: object, name: str, *, allow_negative: bool = True) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    res = Decimal(value) if isinstance(value, int) else value
    if not res.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and res < 0:
        raise ValueError(f"{name} cannot be negative")
    return res


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementDateSchedule:
    """Explicit separation of all eight settlement dates (Section 14.2).

    Each field preserves its own temporal precision (exact ``date`` or
    ``UTCTimestamp``) and remains independent rather than collapsing into a
    single ``settlement_date`` property.
    """

    settlement_reference_date: TemporalPoint | None = None
    settlement_price_publication_date: TemporalPoint | None = None
    settlement_calculation_date: TemporalPoint | None = None
    settlement_due_date: TemporalPoint | None = None
    cash_payment_date: TemporalPoint | None = None
    physical_settlement_date: TemporalPoint | None = None
    final_settlement_date: TemporalPoint | None = None
    settlement_completion_date: TemporalPoint | None = None

    def __post_init__(self) -> None:
        for attr in (
            "settlement_reference_date",
            "settlement_price_publication_date",
            "settlement_calculation_date",
            "settlement_due_date",
            "cash_payment_date",
            "physical_settlement_date",
            "final_settlement_date",
            "settlement_completion_date",
        ):
            object.__setattr__(self, attr, _temporal_point(getattr(self, attr), attr))

    def merge_from(self, other: SettlementDateSchedule) -> SettlementDateSchedule:
        """Return a new schedule filling any unset dates from ``other`` (explicit non-None wins)."""
        if not isinstance(other, SettlementDateSchedule):
            raise TypeError("other must be a SettlementDateSchedule")
        kwargs = {}
        for attr in (
            "settlement_reference_date",
            "settlement_price_publication_date",
            "settlement_calculation_date",
            "settlement_due_date",
            "cash_payment_date",
            "physical_settlement_date",
            "final_settlement_date",
            "settlement_completion_date",
        ):
            ov = getattr(other, attr)
            kwargs[attr] = ov if ov is not None else getattr(self, attr)
        return SettlementDateSchedule(**kwargs)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementPriceReference:
    """Externally supplied or Core-resolved reference price used for settlement."""

    price: Decimal
    reference_date: date
    source_id: str
    published_at: TemporalPoint | None = None
    currency: str | None = None
    price_unit: str | None = None
    benchmark_id: str | None = None
    is_provisional: bool = False
    evidence_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", _dec(self.price, "price", allow_negative=True))
        if type(self.reference_date) is not date:
            raise TypeError("reference_date must be an exact date")
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "published_at", _temporal_point(self.published_at, "published_at"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        if type(self.is_provisional) is not bool:
            raise TypeError("is_provisional must be a bool")
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementQuantityReference:
    """Settlement quantity basis (contracted, accepted, or reconciled quantity)."""

    quantity: Decimal
    quantity_unit: str
    source_id: str
    reference_date: date | None = None
    is_provisional: bool = False
    evidence_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "quantity", _dec(self.quantity, "quantity", allow_negative=False))
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        if self.reference_date is not None and type(self.reference_date) is not date:
            raise TypeError("reference_date must be an exact date")
        if type(self.is_provisional) is not bool:
            raise TypeError("is_provisional must be a bool")
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementElectionRecord:
    """Contractual settlement election (e.g. ICE Brent EFP delivery vs Brent Index cash)."""

    election_id: SettlementElectionId
    instrument_id: InstrumentId
    electing_party_id: str
    elected_method: SettlementMethod
    elected_at: TemporalPoint
    source_id: str
    mechanism_code: str | None = None
    reason: str | None = None
    evidence_reference: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "election_id", SettlementElectionId(self.election_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(
            self, "electing_party_id", _text(self.electing_party_id, "electing_party_id")
        )
        object.__setattr__(self, "elected_method", SettlementMethod(self.elected_method))
        at = _temporal_point(self.elected_at, "elected_at")
        if at is None:
            raise ValueError("elected_at is required")
        object.__setattr__(self, "elected_at", at)
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "mechanism_code", _opt_text(self.mechanism_code, "mechanism_code"))
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementLifecycleRecord:
    """Immutable audit record of a settlement lifecycle event and its tracked obligations."""

    record_id: SettlementRecordId
    instrument_id: InstrumentId
    event_kind: SettlementLifecycleEventKind
    method: SettlementMethod
    status: SettlementLifecycleStatus
    dates: SettlementDateSchedule
    source_id: str
    obligations: tuple[SettlementObligation, ...] = ()
    settlement_result: SettlementResult | None = None
    price_reference: SettlementPriceReference | None = None
    quantity_reference: SettlementQuantityReference | None = None
    is_provisional: bool = False
    supersedes_record_id: SettlementRecordId | None = None
    related_record_id: SettlementRecordId | None = None
    failure_reason: str | None = None
    evidence_reference: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "record_id", SettlementRecordId(self.record_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "event_kind", SettlementLifecycleEventKind(self.event_kind))
        object.__setattr__(self, "method", SettlementMethod(self.method))
        object.__setattr__(self, "status", SettlementLifecycleStatus(self.status))
        if not isinstance(self.dates, SettlementDateSchedule):
            raise TypeError("dates must be a SettlementDateSchedule")
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        obs = tuple(self.obligations)
        for ob in obs:
            if not isinstance(ob, SettlementObligation):
                raise TypeError("obligations must contain SettlementObligation instances")
        if self.settlement_result is not None:
            if not isinstance(self.settlement_result, SettlementResult):
                raise TypeError("settlement_result must be a SettlementResult")
            if not obs and self.settlement_result.obligations:
                obs = tuple(self.settlement_result.obligations)
        object.__setattr__(self, "obligations", obs)
        if self.price_reference is not None and not isinstance(
            self.price_reference, SettlementPriceReference
        ):
            raise TypeError("price_reference must be a SettlementPriceReference")
        if self.quantity_reference is not None and not isinstance(
            self.quantity_reference, SettlementQuantityReference
        ):
            raise TypeError("quantity_reference must be a SettlementQuantityReference")
        if type(self.is_provisional) is not bool:
            raise TypeError("is_provisional must be a bool")
        if self.supersedes_record_id is not None:
            sup = SettlementRecordId(self.supersedes_record_id)
            if sup == self.record_id:
                raise ValueError("Settlement record cannot supersede itself")
            object.__setattr__(self, "supersedes_record_id", sup)
        if self.related_record_id is not None:
            object.__setattr__(
                self, "related_record_id", SettlementRecordId(self.related_record_id)
            )
        object.__setattr__(self, "failure_reason", _opt_text(self.failure_reason, "failure_reason"))
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))

    @property
    def cash_obligations(self) -> tuple[CashObligation, ...]:
        return tuple(ob for ob in self.obligations if isinstance(ob, CashObligation))

    @property
    def physical_obligations(self) -> tuple[PhysicalObligation, ...]:
        return tuple(ob for ob in self.obligations if isinstance(ob, PhysicalObligation))


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementState:
    """Immutable aggregate settlement lifecycle state for a commodity instrument."""

    instrument_id: InstrumentId
    default_method: SettlementMethod = SettlementMethod.CASH
    status: SettlementLifecycleStatus = SettlementLifecycleStatus.SCHEDULED
    dates: SettlementDateSchedule = field(default_factory=SettlementDateSchedule)
    records: tuple[SettlementLifecycleRecord, ...] = ()
    elections: tuple[SettlementElectionRecord, ...] = ()
    adjustments: tuple[SettlementAdjustment, ...] = ()
    latest_price: SettlementPriceReference | None = None
    latest_quantity: SettlementQuantityReference | None = None
    settlement_convention_id: str | None = None
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "default_method", SettlementMethod(self.default_method))
        object.__setattr__(self, "status", SettlementLifecycleStatus(self.status))
        if not isinstance(self.dates, SettlementDateSchedule):
            raise TypeError("dates must be a SettlementDateSchedule")
        object.__setattr__(self, "records", tuple(self.records))
        object.__setattr__(self, "elections", tuple(self.elections))
        object.__setattr__(self, "adjustments", tuple(self.adjustments))
        object.__setattr__(
            self,
            "settlement_convention_id",
            _opt_text(self.settlement_convention_id, "settlement_convention_id"),
        )
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata")

    @property
    def effective_method(self) -> SettlementMethod:
        if self.elections:
            return self.elections[-1].elected_method
        return self.default_method

    def get_record(self, record_id: SettlementRecordId | str) -> SettlementLifecycleRecord | None:
        target = SettlementRecordId(record_id)
        for rec in self.records:
            if rec.record_id == target:
                return rec
        return None

    def active_records(self) -> tuple[SettlementLifecycleRecord, ...]:
        inactive = {SettlementLifecycleStatus.SUPERSEDED, SettlementLifecycleStatus.REVERSED}
        return tuple(r for r in self.records if r.status not in inactive)

    def outstanding_obligations(self) -> tuple[SettlementObligation, ...]:
        settled_statuses = {
            SettlementLifecycleStatus.CONFIRMED,
            SettlementLifecycleStatus.COMPLETED,
            SettlementLifecycleStatus.SUPERSEDED,
            SettlementLifecycleStatus.REVERSED,
        }
        out: list[SettlementObligation] = []
        for rec in self.records:
            if rec.status not in settled_statuses:
                out.extend(rec.obligations)
        return tuple(out)


@dataclass(frozen=True, slots=True)
class SettlementActionResult:
    """Updated immutable :class:`SettlementState`, emitted event, and affected record."""

    state: SettlementState
    event: LifecycleEvent
    record: SettlementLifecycleRecord | None = None
