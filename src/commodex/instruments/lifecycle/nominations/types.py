"""Core immutable types, enums, and quantity ledger for nominations (Section 11).

Explicitly distinguishes all eight nomination/flow/settlement quantity stages:
contracted, nominated, confirmed, scheduled, metered, allocated, accepted,
and settled. Physical flows and allocations must always be externally supplied;
this module never invents metered flows or assumes nominated quantities were
delivered.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import DateRange, DeliveryPeriod
from ....core.conventions.delivery import (
    DeliveryNominationConvention,
    ImbalanceConvention,
)
from ...specifications.identifiers import InstrumentId, _Identifier, _text
from ..delivery.types import convert_delivery_quantity
from ..types import (
    LifecycleEvent,
    LifecycleMetadata,
    TemporalPoint,
    _freeze_mapping,
    _opt_text,
    _temporal_point,
)

__all__ = (
    "NominationId",
    "AllocationId",
    "GateClosureId",
    "NominationKind",
    "NominationStatus",
    "NominationEventKind",
    "QuantityStage",
    "AllocationBasis",
    "GateClosureStatus",
    "QuantityLedger",
    "NominationRecord",
    "PhysicalFlowObservation",
    "AllocationRecord",
    "NominationState",
    "NominationActionResult",
    "convert_nomination_quantity",
)


class NominationId(_Identifier):
    """Unique identifier for a nomination, renomination, or revision record."""

    __slots__ = ()


class AllocationId(_Identifier):
    """Unique identifier for an operator or contractual quantity allocation."""

    __slots__ = ()


class GateClosureId(_Identifier):
    """Unique identifier for a nomination gate closure definition."""

    __slots__ = ()


class NominationKind(StrEnum):
    """Classification of a nomination submission."""

    INITIAL = "initial"
    RENOMINATION = "renomination"
    REVISION = "revision"


class NominationStatus(StrEnum):
    """Lifecycle status of an individual nomination record."""

    DRAFT = "draft"
    SUBMITTED = "submitted"
    CONFIRMED = "confirmed"
    PARTIALLY_CONFIRMED = "partially_confirmed"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    CANCELLED = "cancelled"
    LOCKED = "locked"


class NominationEventKind(StrEnum):
    """All 10 nomination lifecycle events required by Section 11.1."""

    NOMINATION_WINDOW_OPEN = "nomination_window_open"
    INITIAL_NOMINATION = "initial_nomination"
    NOMINATION_CONFIRMATION = "nomination_confirmation"
    NOMINATION_REJECTION = "nomination_rejection"
    RENOMINATION = "renomination"
    GATE_CLOSURE = "gate_closure"
    PHYSICAL_FLOW = "physical_flow"
    ALLOCATION = "allocation"
    IMBALANCE = "imbalance"
    RECONCILIATION = "reconciliation"


class QuantityStage(StrEnum):
    """The eight distinct quantity stages in a continuous-delivery lifecycle."""

    CONTRACTED = "contracted"
    NOMINATED = "nominated"
    CONFIRMED = "confirmed"
    SCHEDULED = "scheduled"
    METERED = "metered"
    ALLOCATED = "allocated"
    ACCEPTED = "accepted"
    SETTLED = "settled"


class AllocationBasis(StrEnum):
    """Contractual or operator methodology used to determine allocated quantity."""

    METERED = "metered"
    PRO_RATA = "pro_rata"
    DEEMED = "deemed"
    OBLIGATION_PRIORITY = "obligation_priority"
    OPERATOR_REPORTED = "operator_reported"
    CUSTOM = "custom"


class GateClosureStatus(StrEnum):
    """Operational state of a nomination gate."""

    OPEN = "open"
    CLOSED = "closed"
    EMERGENCY_OVERRIDE = "emergency_override"


def _dec(value: object, name: str, *, allow_zero: bool = True) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    res = Decimal(value) if isinstance(value, int) else value
    if not res.is_finite():
        raise ValueError(f"{name} must be finite")
    if res < 0 or (not allow_zero and res == 0):
        raise ValueError(f"{name} must be {'non-negative' if allow_zero else 'positive'}")
    return res


def _opt_dec(value: object, name: str) -> Decimal | None:
    if value is None:
        return None
    return _dec(value, name, allow_zero=True)


def convert_nomination_quantity(
    amount: Decimal | int,
    source_unit: str,
    target_unit: str,
) -> Decimal:
    """Convert a nomination/flow/allocation quantity via Core Units."""
    return convert_delivery_quantity(amount, source_unit, target_unit)


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityLedger:
    """Immutable ledger explicitly separating all eight nomination/delivery quantity stages.

    Each stage is independently recorded (``None`` until explicitly supplied or
    recorded by the corresponding lifecycle action). No stage is silently
    defaulted from another.
    """

    quantity_unit: str
    contracted_quantity: Decimal | None = None
    nominated_quantity: Decimal | None = None
    confirmed_quantity: Decimal | None = None
    scheduled_quantity: Decimal | None = None
    metered_quantity: Decimal | None = None
    allocated_quantity: Decimal | None = None
    accepted_quantity: Decimal | None = None
    settled_quantity: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        for attr in (
            "contracted_quantity",
            "nominated_quantity",
            "confirmed_quantity",
            "scheduled_quantity",
            "metered_quantity",
            "allocated_quantity",
            "accepted_quantity",
            "settled_quantity",
        ):
            object.__setattr__(self, attr, _opt_dec(getattr(self, attr), attr))

    def get_stage(self, stage: QuantityStage | str) -> Decimal | None:
        """Return the recorded quantity for ``stage``, or ``None`` if not yet supplied."""
        st = QuantityStage(stage)
        return getattr(self, f"{st.value}_quantity")

    def with_stage(
        self,
        stage: QuantityStage | str,
        quantity: Decimal | int | None,
        *,
        unit: str | None = None,
    ) -> QuantityLedger:
        """Return a new ledger with ``stage`` updated, converting via Core Units if ``unit`` differs."""
        st = QuantityStage(stage)
        if quantity is None:
            converted: Decimal | None = None
        else:
            src_unit = self.quantity_unit if unit is None else _text(unit, "unit")
            converted = convert_nomination_quantity(quantity, src_unit, self.quantity_unit)
        return replace(self, **{f"{st.value}_quantity": converted})

    def recorded_stages(self) -> dict[QuantityStage, Decimal]:
        """Return a mapping of all stages that have an explicitly recorded quantity."""
        out: dict[QuantityStage, Decimal] = {}
        for stage in QuantityStage:
            val = self.get_stage(stage)
            if val is not None:
                out[stage] = val
        return out


@dataclass(frozen=True, slots=True, kw_only=True)
class NominationRecord:
    """Immutable record of an initial nomination, renomination, or revision."""

    nomination_id: NominationId
    instrument_id: InstrumentId
    kind: NominationKind
    status: NominationStatus
    nominating_party_id: str
    nominated_quantity: Decimal
    quantity_unit: str
    submitted_at: TemporalPoint
    counterparty_id: str | None = None
    delivery_point: str | None = None
    delivery_period: DateRange | DeliveryPeriod | None = None
    confirmed_quantity: Decimal | None = None
    scheduled_quantity: Decimal | None = None
    effective_at: TemporalPoint | None = None
    supersedes_nomination_id: NominationId | None = None
    revision_number: int = 1
    reason: str | None = None
    source_id: str | None = None
    evidence_reference: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "nomination_id", NominationId(self.nomination_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "kind", NominationKind(self.kind))
        object.__setattr__(self, "status", NominationStatus(self.status))
        object.__setattr__(
            self,
            "nominating_party_id",
            _text(self.nominating_party_id, "nominating_party_id"),
        )
        object.__setattr__(
            self,
            "nominated_quantity",
            _dec(self.nominated_quantity, "nominated_quantity", allow_zero=True),
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        sub = _temporal_point(self.submitted_at, "submitted_at")
        if sub is None:
            raise ValueError("submitted_at is required")
        object.__setattr__(self, "submitted_at", sub)
        object.__setattr__(self, "counterparty_id", _opt_text(self.counterparty_id, "counterparty_id"))
        object.__setattr__(self, "delivery_point", _opt_text(self.delivery_point, "delivery_point"))
        if self.delivery_period is not None and not isinstance(
            self.delivery_period, (DateRange, DeliveryPeriod)
        ):
            raise TypeError("delivery_period must be a DateRange or DeliveryPeriod")
        object.__setattr__(
            self, "confirmed_quantity", _opt_dec(self.confirmed_quantity, "confirmed_quantity")
        )
        object.__setattr__(
            self, "scheduled_quantity", _opt_dec(self.scheduled_quantity, "scheduled_quantity")
        )
        object.__setattr__(self, "effective_at", _temporal_point(self.effective_at, "effective_at"))
        if self.supersedes_nomination_id is not None:
            sup = NominationId(self.supersedes_nomination_id)
            if sup == self.nomination_id:
                raise ValueError("Nomination cannot supersede itself")
            object.__setattr__(self, "supersedes_nomination_id", sup)
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 1:
            raise ValueError("revision_number must be an integer >= 1")
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))
        object.__setattr__(self, "source_id", _opt_text(self.source_id, "source_id"))
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalFlowObservation:
    """Externally supplied metered physical flow observation (never invented internally)."""

    observation_id: str
    instrument_id: InstrumentId
    metered_quantity: Decimal
    quantity_unit: str
    observed_at: TemporalPoint
    operator_id: str
    source_id: str
    delivery_point: str | None = None
    delivery_period: DateRange | DeliveryPeriod | None = None
    is_provisional: bool = False
    evidence_reference: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(
            self,
            "metered_quantity",
            _dec(self.metered_quantity, "metered_quantity", allow_zero=True),
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        obs = _temporal_point(self.observed_at, "observed_at")
        if obs is None:
            raise ValueError("observed_at is required")
        object.__setattr__(self, "observed_at", obs)
        object.__setattr__(self, "operator_id", _text(self.operator_id, "operator_id"))
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "delivery_point", _opt_text(self.delivery_point, "delivery_point"))
        if self.delivery_period is not None and not isinstance(
            self.delivery_period, (DateRange, DeliveryPeriod)
        ):
            raise TypeError("delivery_period must be a DateRange or DeliveryPeriod")
        if type(self.is_provisional) is not bool:
            raise TypeError("is_provisional must be a bool")
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True, kw_only=True)
class AllocationRecord:
    """Externally supplied or rule-derived quantity attributed to a contractual party."""

    allocation_id: AllocationId
    instrument_id: InstrumentId
    party_id: str
    allocated_quantity: Decimal
    quantity_unit: str
    basis: AllocationBasis
    allocated_at: TemporalPoint
    operator_id: str
    source_id: str
    delivery_point: str | None = None
    delivery_period: DateRange | DeliveryPeriod | None = None
    is_final: bool = False
    supersedes_allocation_id: AllocationId | None = None
    evidence_reference: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "allocation_id", AllocationId(self.allocation_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "party_id", _text(self.party_id, "party_id"))
        object.__setattr__(
            self,
            "allocated_quantity",
            _dec(self.allocated_quantity, "allocated_quantity", allow_zero=True),
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "basis", AllocationBasis(self.basis))
        at = _temporal_point(self.allocated_at, "allocated_at")
        if at is None:
            raise ValueError("allocated_at is required")
        object.__setattr__(self, "allocated_at", at)
        object.__setattr__(self, "operator_id", _text(self.operator_id, "operator_id"))
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "delivery_point", _opt_text(self.delivery_point, "delivery_point"))
        if self.delivery_period is not None and not isinstance(
            self.delivery_period, (DateRange, DeliveryPeriod)
        ):
            raise TypeError("delivery_period must be a DateRange or DeliveryPeriod")
        if type(self.is_final) is not bool:
            raise TypeError("is_final must be a bool")
        if self.supersedes_allocation_id is not None:
            sup = AllocationId(self.supersedes_allocation_id)
            if sup == self.allocation_id:
                raise ValueError("Allocation cannot supersede itself")
            object.__setattr__(self, "supersedes_allocation_id", sup)
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True, kw_only=True)
class NominationState:
    """Immutable aggregate nomination lifecycle state for an instrument and delivery interval."""

    instrument_id: InstrumentId
    quantity_unit: str
    quantities: QuantityLedger | None = None
    contracted_quantity: Decimal | None = None
    delivery_point: str | None = None
    delivery_period: DateRange | DeliveryPeriod | None = None
    convention: DeliveryNominationConvention | None = None
    imbalance_convention: ImbalanceConvention | None = None
    nominations: tuple[NominationRecord, ...] = ()
    flow_observations: tuple[PhysicalFlowObservation, ...] = ()
    allocations: tuple[AllocationRecord, ...] = ()
    gate_status: GateClosureStatus = GateClosureStatus.OPEN
    gate_closed_at: TemporalPoint | None = None
    reconciled: bool = False
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        unit = _text(self.quantity_unit, "quantity_unit")
        object.__setattr__(self, "quantity_unit", unit)

        contracted = _opt_dec(self.contracted_quantity, "contracted_quantity")
        if self.quantities is None:
            ledger = QuantityLedger(quantity_unit=unit, contracted_quantity=contracted)
        else:
            if not isinstance(self.quantities, QuantityLedger):
                raise TypeError("quantities must be a QuantityLedger")
            if self.quantities.quantity_unit != unit:
                raise ValueError(
                    f"QuantityLedger unit {self.quantities.quantity_unit!r} does not match state unit {unit!r}"
                )
            if contracted is not None and self.quantities.contracted_quantity is None:
                ledger = self.quantities.with_stage(QuantityStage.CONTRACTED, contracted)
            else:
                ledger = self.quantities
        object.__setattr__(self, "quantities", ledger)
        object.__setattr__(self, "contracted_quantity", ledger.contracted_quantity)
        object.__setattr__(self, "delivery_point", _opt_text(self.delivery_point, "delivery_point"))
        if self.delivery_period is not None and not isinstance(
            self.delivery_period, (DateRange, DeliveryPeriod)
        ):
            raise TypeError("delivery_period must be a DateRange or DeliveryPeriod")
        if self.convention is not None and not isinstance(
            self.convention, DeliveryNominationConvention
        ):
            raise TypeError("convention must be a DeliveryNominationConvention")
        if self.imbalance_convention is not None and not isinstance(
            self.imbalance_convention, ImbalanceConvention
        ):
            raise TypeError("imbalance_convention must be an ImbalanceConvention")
        noms = tuple(self.nominations)
        for rec in noms:
            if not isinstance(rec, NominationRecord):
                raise TypeError("nominations must contain NominationRecord instances")
        object.__setattr__(self, "nominations", noms)
        flows = tuple(self.flow_observations)
        for obs in flows:
            if not isinstance(obs, PhysicalFlowObservation):
                raise TypeError("flow_observations must contain PhysicalFlowObservation instances")
        object.__setattr__(self, "flow_observations", flows)
        allocs = tuple(self.allocations)
        for alloc in allocs:
            if not isinstance(alloc, AllocationRecord):
                raise TypeError("allocations must contain AllocationRecord instances")
        object.__setattr__(self, "allocations", allocs)
        object.__setattr__(self, "gate_status", GateClosureStatus(self.gate_status))
        object.__setattr__(
            self, "gate_closed_at", _temporal_point(self.gate_closed_at, "gate_closed_at")
        )
        if type(self.reconciled) is not bool:
            raise TypeError("reconciled must be a bool")
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata")

    def get_nomination(self, nomination_id: NominationId | str) -> NominationRecord | None:
        """Look up a nomination record by identifier."""
        target = NominationId(nomination_id)
        for rec in self.nominations:
            if rec.nomination_id == target:
                return rec
        return None

    def active_nomination(self) -> NominationRecord | None:
        """Return the latest non-superseded, non-cancelled, non-rejected nomination, if any."""
        inactive = {
            NominationStatus.SUPERSEDED,
            NominationStatus.CANCELLED,
            NominationStatus.REJECTED,
        }
        for rec in reversed(self.nominations):
            if rec.status not in inactive:
                return rec
        return None

    def latest_flow_observation(self) -> PhysicalFlowObservation | None:
        """Return the most recently recorded externally supplied physical flow observation."""
        return self.flow_observations[-1] if self.flow_observations else None

    def active_allocations(self) -> tuple[AllocationRecord, ...]:
        """Return all allocation records not superseded by a later allocation."""
        superseded = {
            a.supersedes_allocation_id
            for a in self.allocations
            if a.supersedes_allocation_id is not None
        }
        return tuple(a for a in self.allocations if a.allocation_id not in superseded)


@dataclass(frozen=True, slots=True)
class NominationActionResult:
    """Updated immutable :class:`NominationState` paired with its emitted :class:`LifecycleEvent`."""

    state: NominationState
    event: LifecycleEvent
