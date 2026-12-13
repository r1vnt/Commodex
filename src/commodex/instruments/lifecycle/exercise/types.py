"""Core immutable types and enums for option exercise and assignment lifecycles (Section 13).

Reuses Core Contract exercise conventions (:class:`ExerciseStyleConvention`,
:class:`ExerciseOutcomeConvention`, :class:`ExerciseStyle`,
:class:`ExerciseMethod`, :class:`ExerciseOutcomeType`) while keeping exercise
processing strictly separate from option valuation and optimal exercise models.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.contract.enums import (
    ExerciseMethod,
    ExerciseOutcomeType,
    ExerciseStyle,
)
from ....core.conventions.contract.exercise_outcome import ExerciseOutcomeConvention
from ....core.conventions.contract.exercise_style import (
    ExerciseStyleConvention,
    ExerciseWindow,
)
from ...specifications.identifiers import InstrumentId, _Identifier, _text
from ..notices.types import NoticeRecord
from ..types import (
    LifecycleEvent,
    LifecycleMetadata,
    TemporalPoint,
    _freeze_mapping,
    _opt_text,
    _temporal_point,
)

__all__ = (
    # Core convention re-exports
    "ExerciseStyle",
    "ExerciseMethod",
    "ExerciseOutcomeType",
    "ExerciseStyleConvention",
    "ExerciseOutcomeConvention",
    "ExerciseWindow",
    # Lifecycle exercise identifiers & enums
    "ExerciseId",
    "AssignmentId",
    "PositionInstructionId",
    "OptionRight",
    "OptionLifecycleStatus",
    "AssignmentMethod",
    "PositionDirection",
    # Records & state
    "ExerciseRecord",
    "AssignmentRecord",
    "PositionCreationInstruction",
    "ExerciseOutcomeRecord",
    "LapseRecord",
    "ExerciseState",
    "ExerciseActionResult",
)


class ExerciseId(_Identifier):
    """Unique identifier for an option exercise instruction or execution."""

    __slots__ = ()


class AssignmentId(_Identifier):
    """Unique identifier for an option assignment allocated to a writer."""

    __slots__ = ()


class PositionInstructionId(_Identifier):
    """Unique identifier for a derived underlying position creation instruction."""

    __slots__ = ()


class OptionRight(StrEnum):
    """Contractual option right (call or put)."""

    CALL = "call"
    PUT = "put"


class OptionLifecycleStatus(StrEnum):
    """Operational lifecycle state of an option's exercise rights."""

    ACTIVE = "active"
    EXERCISE_ELIGIBLE = "exercise_eligible"
    PARTIALLY_EXERCISED = "partially_exercised"
    EXERCISED = "exercised"
    ASSIGNED = "assigned"
    LAPSED = "lapsed"
    ABANDONED = "abandoned"
    COMPLETED = "completed"


class AssignmentMethod(StrEnum):
    """Mechanism by which exercise is allocated to option writers."""

    PRO_RATA = "pro_rata"
    RANDOM = "random"
    FIFO = "fifo"
    BILATERAL = "bilateral"
    CLEARING_HOUSE_SUPPLIED = "clearing_house_supplied"


class PositionDirection(StrEnum):
    """Direction of a derived underlying position created by option exercise."""

    LONG = "long"
    SHORT = "short"


def _dec(
    value: object,
    name: str,
    *,
    allow_negative: bool = False,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    res = Decimal(value) if isinstance(value, int) else value
    if not res.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and res < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and res == 0:
        raise ValueError(f"{name} must be positive")
    return res


def _opt_dec(value: object, name: str, *, allow_negative: bool = True) -> Decimal | None:
    if value is None:
        return None
    return _dec(value, name, allow_negative=allow_negative, allow_zero=True)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseRecord:
    """Immutable record of a processed valid option exercise event."""

    exercise_id: ExerciseId
    instrument_id: InstrumentId
    holder_id: str
    exercised_quantity: Decimal
    quantity_unit: str
    exercise_at: TemporalPoint
    style: ExerciseStyle
    method: ExerciseMethod
    source_id: str
    reference_price: Decimal | None = None
    strike_price: Decimal | None = None
    intrinsic_value: Decimal | None = None
    is_partial: bool = False
    notice_id: str | None = None
    condition_satisfied: bool | None = None
    evidence_reference: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "exercise_id", ExerciseId(self.exercise_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "holder_id", _text(self.holder_id, "holder_id"))
        object.__setattr__(
            self,
            "exercised_quantity",
            _dec(self.exercised_quantity, "exercised_quantity", allow_zero=False),
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        at = _temporal_point(self.exercise_at, "exercise_at")
        if at is None:
            raise ValueError("exercise_at is required")
        object.__setattr__(self, "exercise_at", at)
        object.__setattr__(self, "style", ExerciseStyle(self.style))
        object.__setattr__(self, "method", ExerciseMethod(self.method))
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(
            self, "reference_price", _opt_dec(self.reference_price, "reference_price", allow_negative=True)
        )
        object.__setattr__(
            self, "strike_price", _opt_dec(self.strike_price, "strike_price", allow_negative=True)
        )
        object.__setattr__(
            self, "intrinsic_value", _opt_dec(self.intrinsic_value, "intrinsic_value", allow_negative=False)
        )
        if type(self.is_partial) is not bool:
            raise TypeError("is_partial must be a bool")
        object.__setattr__(self, "notice_id", _opt_text(self.notice_id, "notice_id"))
        if self.condition_satisfied is not None and type(self.condition_satisfied) is not bool:
            raise TypeError("condition_satisfied must be a bool or None")
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True, kw_only=True)
class AssignmentRecord:
    """Immutable record of an option assignment allocated to a short writer."""

    assignment_id: AssignmentId
    exercise_id: ExerciseId
    instrument_id: InstrumentId
    writer_id: str
    assigned_quantity: Decimal
    quantity_unit: str
    assigned_at: TemporalPoint
    source_id: str
    method: AssignmentMethod = AssignmentMethod.CLEARING_HOUSE_SUPPLIED
    clearing_house_id: str | None = None
    evidence_reference: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "assignment_id", AssignmentId(self.assignment_id))
        object.__setattr__(self, "exercise_id", ExerciseId(self.exercise_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "writer_id", _text(self.writer_id, "writer_id"))
        object.__setattr__(
            self,
            "assigned_quantity",
            _dec(self.assigned_quantity, "assigned_quantity", allow_zero=False),
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        at = _temporal_point(self.assigned_at, "assigned_at")
        if at is None:
            raise ValueError("assigned_at is required")
        object.__setattr__(self, "assigned_at", at)
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "method", AssignmentMethod(self.method))
        object.__setattr__(
            self, "clearing_house_id", _opt_text(self.clearing_house_id, "clearing_house_id")
        )
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PositionCreationInstruction:
    """Instruction to establish an underlying futures, forward, or swap position upon exercise."""

    instruction_id: PositionInstructionId
    instrument_id: InstrumentId
    underlying_contract_reference: str
    party_id: str
    direction: PositionDirection
    quantity: Decimal
    quantity_unit: str
    created_at: TemporalPoint
    exercise_id: ExerciseId
    source_id: str
    counterparty_id: str | None = None
    entry_price: Decimal | None = None
    assignment_id: AssignmentId | None = None
    settlement_convention_id: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "instruction_id", PositionInstructionId(self.instruction_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(
            self,
            "underlying_contract_reference",
            _text(self.underlying_contract_reference, "underlying_contract_reference"),
        )
        object.__setattr__(self, "party_id", _text(self.party_id, "party_id"))
        object.__setattr__(self, "direction", PositionDirection(self.direction))
        object.__setattr__(self, "quantity", _dec(self.quantity, "quantity", allow_zero=False))
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        at = _temporal_point(self.created_at, "created_at")
        if at is None:
            raise ValueError("created_at is required")
        object.__setattr__(self, "created_at", at)
        object.__setattr__(self, "exercise_id", ExerciseId(self.exercise_id))
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "counterparty_id", _opt_text(self.counterparty_id, "counterparty_id"))
        object.__setattr__(
            self, "entry_price", _opt_dec(self.entry_price, "entry_price", allow_negative=True)
        )
        if self.assignment_id is not None:
            object.__setattr__(self, "assignment_id", AssignmentId(self.assignment_id))
        object.__setattr__(
            self,
            "settlement_convention_id",
            _opt_text(self.settlement_convention_id, "settlement_convention_id"),
        )
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseOutcomeRecord:
    """Contractual obligation or position outcome generated by a valid option exercise."""

    outcome_id: str
    exercise_id: ExerciseId
    instrument_id: InstrumentId
    outcome_type: ExerciseOutcomeType
    exercised_quantity: Decimal
    quantity_unit: str
    settlement_currency: str | None = None
    cash_settlement_required: bool = False
    physical_delivery_required: bool = False
    position_instructions: tuple[PositionCreationInstruction, ...] = ()
    settlement_convention_id: str | None = None
    delivery_convention_id: str | None = None
    payment_convention_id: str | None = None
    due_at: TemporalPoint | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_id", _text(self.outcome_id, "outcome_id"))
        object.__setattr__(self, "exercise_id", ExerciseId(self.exercise_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "outcome_type", ExerciseOutcomeType(self.outcome_type))
        object.__setattr__(
            self,
            "exercised_quantity",
            _dec(self.exercised_quantity, "exercised_quantity", allow_zero=False),
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(
            self, "settlement_currency", _opt_text(self.settlement_currency, "settlement_currency")
        )
        object.__setattr__(self, "position_instructions", tuple(self.position_instructions))
        object.__setattr__(
            self,
            "settlement_convention_id",
            _opt_text(self.settlement_convention_id, "settlement_convention_id"),
        )
        object.__setattr__(
            self,
            "delivery_convention_id",
            _opt_text(self.delivery_convention_id, "delivery_convention_id"),
        )
        object.__setattr__(
            self,
            "payment_convention_id",
            _opt_text(self.payment_convention_id, "payment_convention_id"),
        )
        object.__setattr__(self, "due_at", _temporal_point(self.due_at, "due_at"))


@dataclass(frozen=True, slots=True, kw_only=True)
class LapseRecord:
    """Record of unexercised option expiration or contrary abandonment."""

    lapse_id: str
    instrument_id: InstrumentId
    lapsed_quantity: Decimal
    quantity_unit: str
    lapsed_at: TemporalPoint
    source_id: str
    reason: str = "Expired unexercised"
    is_contrary_abandonment: bool = False
    evidence_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "lapse_id", _text(self.lapse_id, "lapse_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(
            self, "lapsed_quantity", _dec(self.lapsed_quantity, "lapsed_quantity", allow_zero=True)
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        at = _temporal_point(self.lapsed_at, "lapsed_at")
        if at is None:
            raise ValueError("lapsed_at is required")
        object.__setattr__(self, "lapsed_at", at)
        object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        if type(self.is_contrary_abandonment) is not bool:
            raise TypeError("is_contrary_abandonment must be a bool")
        object.__setattr__(
            self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference")
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseState:
    """Immutable aggregate lifecycle state for an option's exercise and assignment rights."""

    instrument_id: InstrumentId
    total_quantity: Decimal
    style_convention: ExerciseStyleConvention
    outcome_convention: ExerciseOutcomeConvention
    quantity_unit: str = "contracts"
    option_right: OptionRight | None = None
    strike_price: Decimal | None = None
    status: OptionLifecycleStatus = OptionLifecycleStatus.ACTIVE
    exercises: tuple[ExerciseRecord, ...] = ()
    assignments: tuple[AssignmentRecord, ...] = ()
    outcomes: tuple[ExerciseOutcomeRecord, ...] = ()
    position_instructions: tuple[PositionCreationInstruction, ...] = ()
    lapse: LapseRecord | None = None
    notices: tuple[NoticeRecord, ...] = ()
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(
            self, "total_quantity", _dec(self.total_quantity, "total_quantity", allow_zero=False)
        )
        if not isinstance(self.style_convention, ExerciseStyleConvention):
            raise TypeError("style_convention must be an ExerciseStyleConvention")
        if not isinstance(self.outcome_convention, ExerciseOutcomeConvention):
            raise TypeError("outcome_convention must be an ExerciseOutcomeConvention")
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        if self.option_right is not None:
            object.__setattr__(self, "option_right", OptionRight(self.option_right))
        object.__setattr__(
            self, "strike_price", _opt_dec(self.strike_price, "strike_price", allow_negative=True)
        )
        object.__setattr__(self, "status", OptionLifecycleStatus(self.status))
        object.__setattr__(self, "exercises", tuple(self.exercises))
        object.__setattr__(self, "assignments", tuple(self.assignments))
        object.__setattr__(self, "outcomes", tuple(self.outcomes))
        object.__setattr__(self, "position_instructions", tuple(self.position_instructions))
        if self.lapse is not None and not isinstance(self.lapse, LapseRecord):
            raise TypeError("lapse must be a LapseRecord")
        object.__setattr__(self, "notices", tuple(self.notices))
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata")

    @property
    def exercised_quantity(self) -> Decimal:
        return sum((e.exercised_quantity for e in self.exercises), Decimal("0"))

    @property
    def assigned_quantity(self) -> Decimal:
        return sum((a.assigned_quantity for a in self.assignments), Decimal("0"))

    @property
    def remaining_quantity(self) -> Decimal:
        if self.lapse is not None:
            return Decimal("0")
        return max(Decimal("0"), self.total_quantity - self.exercised_quantity)

    @property
    def is_fully_exercised(self) -> bool:
        return self.exercised_quantity >= self.total_quantity

    @property
    def is_lapsed(self) -> bool:
        return self.lapse is not None

    def get_exercise(self, exercise_id: ExerciseId | str) -> ExerciseRecord | None:
        target = ExerciseId(exercise_id)
        for ex in self.exercises:
            if ex.exercise_id == target:
                return ex
        return None


@dataclass(frozen=True, slots=True)
class ExerciseActionResult:
    """Updated immutable :class:`ExerciseState` paired with primary and derived lifecycle events."""

    state: ExerciseState
    event: LifecycleEvent
    derived_events: tuple[LifecycleEvent, ...] = ()
