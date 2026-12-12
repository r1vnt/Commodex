"""Immutable, data-only rolling definitions and plans."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256

from ..lifecycle.types import (
    ContractLifecycle,
    ContractReference,
    _freeze,
    _wire,
    instant,
)
from ..types import IntervalSet, UTCTimestamp
from .enums import *
from .exceptions import InvalidRollSpecification


def number(value):
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise TypeError("Use Decimal, integer or numeric text for roll arithmetic.")
    result = Decimal(value)
    if not result.is_finite():
        raise InvalidRollSpecification("Roll values must be finite.")
    digits = result.as_tuple()
    if len(digits.digits) > 1000 or abs(digits.exponent) > 1000:
        raise InvalidRollSpecification(
            "Roll numeric inputs exceed the 1,000-digit/decimal-place resource limit."
        )
    return result


def identifier(value):
    if type(value) is not str or not value.strip():
        raise InvalidRollSpecification("Expected a nonempty identifier.")
    return value


def positive_integer(value, maximum=100000):
    if type(value) is not int or not 1 <= value <= maximum:
        raise InvalidRollSpecification(f"Expected an integer in 1..{maximum}.")
    return value


def freeze_provenance(value):
    from ..types import CalendarProvenance

    values = (value,) if isinstance(value, CalendarProvenance) else tuple(value)
    if any(not isinstance(source, CalendarProvenance) for source in values):
        raise TypeError("Roll provenance requires CalendarProvenance records.")
    return _freeze(values)


def roll_hash(value):
    payload = {
        f.name: _wire(getattr(value, f.name))
        for f in fields(value)
        if f.name != "content_hash"
    }
    return sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class WeightProfileSpec:
    profile_id: str = "CUSTOM.LINEAR"
    profile_type: RollWeightProfile = RollWeightProfile.LINEAR
    transfer_steps: int = 5
    shape_parameter: Decimal | None = None
    initial_weight: Decimal = Decimal(0)
    terminal_weight: Decimal = Decimal(1)
    custom_weights: tuple[Decimal, ...] | None = None
    require_monotonicity: bool = True
    allow_negative_weights: bool = False
    maximum_step_transfer: Decimal | None = None
    precision: int = 34
    tolerance: Decimal = Decimal("1e-28")
    immediate_step: int = 1

    def __post_init__(self):
        identifier(self.profile_id)
        positive_integer(self.transfer_steps)
        if (
            type(self.immediate_step) is not int
            or not 1 <= self.immediate_step <= self.transfer_steps
        ):
            raise InvalidRollSpecification(
                "Immediate transfer step must lie in 1..transfer_steps."
            )
        object.__setattr__(
            self, "profile_type", RollWeightProfile.from_wire(self.profile_type)
        )
        for name in ("initial_weight", "terminal_weight", "tolerance"):
            object.__setattr__(self, name, number(getattr(self, name)))
        for name in ("shape_parameter", "maximum_step_transfer"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, number(getattr(self, name)))
        if self.custom_weights is not None:
            object.__setattr__(
                self, "custom_weights", tuple(number(v) for v in self.custom_weights)
            )
        if type(self.precision) is not int or not 16 <= self.precision <= 80:
            raise InvalidRollSpecification("Precision must lie in 16..80.")
        if self.tolerance < 0:
            raise InvalidRollSpecification("Tolerance cannot be negative.")
        if self.maximum_step_transfer is not None and self.maximum_step_transfer <= 0:
            raise InvalidRollSpecification("Maximum transfer must be positive.")
        for name in ("require_monotonicity", "allow_negative_weights"):
            if type(getattr(self, name)) is not bool:
                raise TypeError("Weight policies must be bool.")


@dataclass(frozen=True, slots=True)
class ObservationSettings:
    availability: AvailabilityPolicy = AvailabilityPolicy.LATER
    max_age: timedelta = timedelta(days=3)
    allow_preliminary: bool = False
    source_priority: tuple[str, ...] = ()
    expected_period_ends: tuple[UTCTimestamp, ...] = ()

    def __post_init__(self):
        object.__setattr__(
            self, "availability", AvailabilityPolicy.from_wire(self.availability)
        )
        if not isinstance(self.max_age, timedelta) or self.max_age < timedelta():
            raise InvalidRollSpecification("Invalid observation age.")
        if type(self.allow_preliminary) is not bool:
            raise TypeError("allow_preliminary must be bool.")
        object.__setattr__(
            self, "source_priority", tuple(identifier(v) for v in self.source_priority)
        )
        if len(set(self.source_priority)) != len(self.source_priority):
            raise InvalidRollSpecification("Duplicate provider priority.")
        object.__setattr__(
            self,
            "expected_period_ends",
            tuple(instant(v) for v in self.expected_period_ends),
        )
        if tuple(sorted(set(self.expected_period_ends))) != self.expected_period_ends:
            raise InvalidRollSpecification(
                "Expected observation periods must be strictly chronological."
            )


@dataclass(frozen=True, slots=True)
class RollMarketObservation:
    observation_id: str
    contract_id: str
    observation_type: ObservationType
    value: Decimal
    observation_timestamp: UTCTimestamp
    observation_period_end: UTCTimestamp
    published_at: UTCTimestamp | None
    received_at: UTCTimestamp | None
    recorded_at: UTCTimestamp
    revision_id: str | None = None
    is_preliminary: bool = False
    is_corrected: bool = False
    source_id: str = "custom"

    def __post_init__(self):
        for name in ("observation_id", "contract_id", "source_id"):
            identifier(getattr(self, name))
        object.__setattr__(
            self, "observation_type", ObservationType.from_wire(self.observation_type)
        )
        object.__setattr__(self, "value", number(self.value))
        for name in (
            "observation_timestamp",
            "observation_period_end",
            "recorded_at",
            "published_at",
            "received_at",
        ):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        if self.observation_timestamp > self.observation_period_end:
            raise InvalidRollSpecification("Observation period is reversed.")
        nonnegative = {
            ObservationType.VOLUME,
            ObservationType.OPEN_INTEREST,
            ObservationType.SPREAD,
            ObservationType.MARKET_DEPTH,
            ObservationType.BID_SIZE,
            ObservationType.ASK_SIZE,
            ObservationType.TRADE_COUNT,
            ObservationType.VOLATILITY,
            ObservationType.AVAILABLE_POSITION_CAPACITY,
        }
        if self.observation_type in nonnegative and self.value < 0:
            raise InvalidRollSpecification(
                "A count, depth or spread cannot be negative."
            )
        for name in ("is_preliminary", "is_corrected"):
            if type(getattr(self, name)) is not bool:
                raise TypeError("Observation flags must be bool.")


@dataclass(frozen=True, slots=True)
class RollTriggerSpec:
    trigger_type: RollTriggerType = RollTriggerType.CONTRACT_EVENT
    event_type: str = "LTD"
    fixed_date: date | None = None
    date_rule: object | None = None
    threshold: Decimal = Decimal(1)
    persistence: int = 1
    comparison: str = ">="
    lookback: timedelta = timedelta(days=30)
    children: tuple[RollTriggerSpec, ...] = ()
    combination: str = "all"
    custom_id: str | None = None
    observation_type: ObservationType | None = None
    holding_period: timedelta | None = None
    lead_time: timedelta = timedelta()

    def __post_init__(self):
        object.__setattr__(
            self, "trigger_type", RollTriggerType.from_wire(self.trigger_type)
        )
        object.__setattr__(self, "threshold", number(self.threshold))
        positive_integer(self.persistence, 10000)
        object.__setattr__(self, "children", tuple(self.children))
        if self.fixed_date is not None and type(self.fixed_date) is not date:
            raise TypeError("fixed_date must be a date.")
        if self.comparison not in (">", ">=", "<", "<="):
            raise InvalidRollSpecification("Invalid threshold comparison.")
        if self.combination not in ("all", "any"):
            raise InvalidRollSpecification("Composite trigger must use all/any.")
        if not isinstance(self.lookback, timedelta) or self.lookback <= timedelta():
            raise InvalidRollSpecification("Lookback must be positive.")
        if self.date_rule is not None:
            from ..date_rules import validate_rule

            validate_rule(self.date_rule)
        if self.observation_type is not None:
            object.__setattr__(
                self,
                "observation_type",
                ObservationType.from_wire(self.observation_type),
            )
        if self.holding_period is not None and (
            not isinstance(self.holding_period, timedelta)
            or self.holding_period < timedelta()
        ):
            raise InvalidRollSpecification(
                "Holding period must be a nonnegative timedelta."
            )
        if not isinstance(self.lead_time, timedelta) or self.lead_time < timedelta():
            raise InvalidRollSpecification(
                "Trigger lead time must be a nonnegative timedelta."
            )


@dataclass(frozen=True, slots=True)
class ContractSelectionSpec:
    selection_type: ContractSelectionType = ContractSelectionType.NEXT_LISTED_CONTRACT
    deferred_rank: int = 1
    target_count: int = 1
    designated_contract_ids: tuple[str, ...] = ()
    target_maturity: Decimal | None = None
    custom_id: str | None = None

    def __post_init__(self):
        object.__setattr__(
            self, "selection_type", ContractSelectionType.from_wire(self.selection_type)
        )
        positive_integer(self.deferred_rank)
        positive_integer(self.target_count)
        object.__setattr__(
            self,
            "designated_contract_ids",
            tuple(identifier(v) for v in self.designated_contract_ids),
        )
        if self.target_maturity is not None:
            object.__setattr__(self, "target_maturity", number(self.target_maturity))


@dataclass(frozen=True, slots=True)
class ContractTieBreakPolicy:
    criteria: tuple[TieBreakCriterion, ...] = (TieBreakCriterion.MATURITY,)
    ascending: tuple[bool, ...] = (True,)
    tolerance: Decimal = Decimal(0)
    final_canonical_order: bool = True

    def __post_init__(self):
        object.__setattr__(
            self,
            "criteria",
            tuple(TieBreakCriterion.from_wire(v) for v in self.criteria),
        )
        object.__setattr__(self, "ascending", tuple(self.ascending))
        object.__setattr__(self, "tolerance", number(self.tolerance))
        if len(self.criteria) != len(self.ascending) or any(
            type(v) is not bool for v in self.ascending
        ):
            raise InvalidRollSpecification("Tie-break directions must match criteria.")
        if self.tolerance < 0 or self.final_canonical_order is not True:
            raise InvalidRollSpecification(
                "Stable canonical final ordering is required."
            )


@dataclass(frozen=True, slots=True)
class RollConstraint:
    constraint_id: str
    kind: str = "event_deadline"
    event_type: str = "LTD"
    severity: RollConstraintSeverity = RollConstraintSeverity.HARD
    buffer: int | timedelta = 0
    buffer_basis: str = "calendar_days"
    calendar_id: str | None = None
    threshold: Decimal | None = None
    applies_to: str = "outgoing"

    def __post_init__(self):
        identifier(self.constraint_id)
        object.__setattr__(
            self, "severity", RollConstraintSeverity.from_wire(self.severity)
        )
        if self.kind not in (
            "event_deadline",
            "broker_deadline",
            "minimum_maturity",
            "maximum_maturity",
            "minimum_session_duration",
            "common_trading",
            "maximum_transfer",
            "minimum_liquidity",
            "maximum_participation",
            "seasonal_compatibility",
            "position_limit",
        ):
            raise InvalidRollSpecification("Unknown roll constraint.")
        if (
            self.event_type in ("LTD", "LTT")
            and self.kind == "event_deadline"
            and self.severity != RollConstraintSeverity.HARD
        ):
            raise InvalidRollSpecification(
                "Contractual trading termination is always a hard constraint."
            )
        if self.buffer_basis not in (
            "calendar_days",
            "business_days",
            "trading_days",
            "elapsed",
        ):
            raise InvalidRollSpecification("Unknown buffer basis.")
        if self.buffer_basis == "elapsed":
            if not isinstance(self.buffer, timedelta) or self.buffer < timedelta():
                raise InvalidRollSpecification(
                    "Elapsed buffer must be a nonnegative timedelta."
                )
        elif type(self.buffer) is not int or self.buffer < 0:
            raise InvalidRollSpecification("Date buffer must be a nonnegative integer.")
        if self.applies_to not in ("outgoing", "incoming", "all"):
            raise InvalidRollSpecification("Invalid constraint scope.")
        if self.threshold is not None:
            object.__setattr__(self, "threshold", number(self.threshold))


@dataclass(frozen=True, slots=True)
class RollWindowSpec:
    window_type: str = "common_session"
    transfer_steps: int = 5
    start_date: date | None = None
    end_date: date | None = None
    policy: RollWindowPolicy = RollWindowPolicy.FIXED_END
    explicit_intervals: tuple[object, ...] = ()
    max_search_days: int = 366
    explicit_windows: tuple[object, ...] = ()

    def __post_init__(self):
        if self.window_type not in (
            "calendar_days",
            "business_days",
            "trading_days",
            "common_trading_days",
            "common_session",
            "intraday",
            "fixed_dates",
            "event_relative",
            "index",
            "adaptive",
            "custom",
        ):
            raise InvalidRollSpecification("Unknown roll window type.")
        positive_integer(self.transfer_steps)
        positive_integer(self.max_search_days, 36600)
        object.__setattr__(self, "policy", RollWindowPolicy.from_wire(self.policy))
        object.__setattr__(self, "explicit_intervals", tuple(self.explicit_intervals))
        object.__setattr__(self, "explicit_windows", tuple(self.explicit_windows))
        if self.explicit_intervals and self.explicit_windows:
            raise InvalidRollSpecification(
                "Choose labelled windows or raw intervals, not both."
            )
        for name in ("start_date", "end_date"):
            if (
                getattr(self, name) is not None
                and type(getattr(self, name)) is not date
            ):
                raise TypeError("Window bounds must be dates.")
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.start_date > self.end_date
        ):
            raise InvalidRollSpecification("Window dates are reversed.")


@dataclass(frozen=True, slots=True)
class RollStrategySpec:
    strategy_id: str
    trigger: RollTriggerSpec = field(default_factory=RollTriggerSpec)
    selector: ContractSelectionSpec = field(default_factory=ContractSelectionSpec)
    window: RollWindowSpec = field(default_factory=RollWindowSpec)
    weight_profile: WeightProfileSpec = field(default_factory=WeightProfileSpec)
    constraints: tuple[RollConstraint, ...] = ()
    exposure_basis: RollExposureBasis = RollExposureBasis.CONTRACT_COUNT
    observation_policy: ObservationPolicy = ObservationPolicy.RAISE
    tie_break_policy: ContractTieBreakPolicy = field(
        default_factory=ContractTieBreakPolicy
    )
    infeasible_policy: InfeasibleRollPolicy = InfeasibleRollPolicy.RAISE
    effective_from: date = date.min
    effective_to: date | None = None
    version: str = "1"
    provenance: tuple[object, ...] = ()
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    observation_settings: ObservationSettings = field(
        default_factory=ObservationSettings
    )
    allocation_total: Decimal = Decimal(1)
    maximum_gross_weight: Decimal | None = None
    allow_delivery_exposure: bool = False
    position_side: str | None = None
    settlement_election: str | None = None
    methodology: object | None = None

    def __post_init__(self):
        identifier(self.strategy_id)
        identifier(self.version)
        for name, enum in (
            ("exposure_basis", RollExposureBasis),
            ("observation_policy", ObservationPolicy),
            ("infeasible_policy", InfeasibleRollPolicy),
        ):
            object.__setattr__(self, name, enum.from_wire(getattr(self, name)))
        object.__setattr__(self, "constraints", tuple(self.constraints))
        object.__setattr__(self, "provenance", freeze_provenance(self.provenance))
        for name in ("published_at", "recorded_at"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        if (
            type(self.effective_from) is not date
            or self.effective_to is not None
            and (
                type(self.effective_to) is not date
                or self.effective_to <= self.effective_from
            )
        ):
            raise InvalidRollSpecification(
                "Invalid half-open strategy effective range."
            )
        if self.window.transfer_steps != self.weight_profile.transfer_steps:
            raise InvalidRollSpecification("Window and weight transfer counts differ.")
        object.__setattr__(self, "allocation_total", number(self.allocation_total))
        if self.maximum_gross_weight is not None:
            object.__setattr__(
                self, "maximum_gross_weight", number(self.maximum_gross_weight)
            )
            if self.maximum_gross_weight < 0:
                raise InvalidRollSpecification(
                    "Maximum gross weight cannot be negative."
                )
        if type(self.allow_delivery_exposure) is not bool:
            raise TypeError("allow_delivery_exposure must be bool.")
        if self.position_side not in (None, "long", "short"):
            raise InvalidRollSpecification("Position side must be long or short.")
        if self.settlement_election not in (None, "physical", "cash"):
            raise InvalidRollSpecification("Unknown settlement election.")
        if self.methodology is not None:
            from .strategies.index_based import IndexRollMethodology

            if not isinstance(self.methodology, IndexRollMethodology):
                raise TypeError("Expected a code-owned IndexRollMethodology record.")


@dataclass(frozen=True, slots=True)
class RollContract:
    reference: ContractReference
    lifecycle: ContractLifecycle
    maturity: UTCTimestamp
    listed_at: UTCTimestamp | None = None
    listing_known_at: UTCTimestamp | None = None
    is_projected: bool = False
    exposure_group: str | None = None
    season: str | None = None
    maturity_anchor: str = "explicit"

    def __post_init__(self):
        if self.lifecycle.contract != self.reference:
            raise InvalidRollSpecification("Lifecycle contract identity mismatch.")
        for name in ("maturity", "listed_at", "listing_known_at"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        if type(self.is_projected) is not bool:
            raise TypeError("is_projected must be bool.")
        identifier(self.maturity_anchor)

    @property
    def contract_id(self):
        return self.reference.contract_id


@dataclass(frozen=True, slots=True)
class ContractEligibilityResult:
    contract_id: str
    eligible: bool
    satisfied_constraints: tuple[str, ...]
    failed_constraints: tuple[str, ...]
    unresolved_constraints: tuple[str, ...]
    evaluated_at: UTCTimestamp
    as_of: UTCTimestamp
    provenance: tuple[object, ...] = ()


@dataclass(frozen=True, slots=True)
class ConstraintResult:
    constraint_id: str
    severity: RollConstraintSeverity
    satisfied: bool | None
    reason: str
    measured_value: object | None = None
    threshold: object | None = None

    def __post_init__(self):
        identifier(self.constraint_id)
        identifier(self.reason)
        object.__setattr__(
            self, "severity", RollConstraintSeverity.from_wire(self.severity)
        )
        if self.satisfied is not None and type(self.satisfied) is not bool:
            raise TypeError("Constraint outcome must be bool or unknown.")
        for name in ("measured_value", "threshold"):
            value = getattr(self, name)
            if value is not None and type(value) is not bool:
                object.__setattr__(self, name, number(value))


@dataclass(frozen=True, slots=True)
class TriggerResult:
    triggered: bool | None
    decision_timestamp: UTCTimestamp
    observation_ids: tuple[str, ...] = ()
    trace: tuple[object, ...] = ()
    warnings: tuple[str, ...] = ()

    def __post_init__(self):
        if self.triggered is not None and type(self.triggered) is not bool:
            raise TypeError("Trigger outcome must be bool or unknown.")
        object.__setattr__(self, "decision_timestamp", instant(self.decision_timestamp))
        object.__setattr__(
            self,
            "observation_ids",
            tuple(identifier(value) for value in self.observation_ids),
        )
        object.__setattr__(self, "trace", _freeze(tuple(self.trace)))
        object.__setattr__(
            self, "warnings", tuple(identifier(value) for value in self.warnings)
        )


@dataclass(frozen=True, slots=True)
class ContractWeight:
    contract_id: str
    weight: Decimal

    def __post_init__(self):
        identifier(self.contract_id)
        object.__setattr__(self, "weight", number(self.weight))


@dataclass(frozen=True, slots=True)
class ExposureTransfer:
    source_contract_id: str
    target_contract_id: str
    weight: Decimal

    def __post_init__(self):
        identifier(self.source_contract_id)
        identifier(self.target_contract_id)
        object.__setattr__(self, "weight", number(self.weight))
        if self.weight < 0 or self.source_contract_id == self.target_contract_id:
            raise InvalidRollSpecification(
                "Transfers require distinct contracts and nonnegative size."
            )


@dataclass(frozen=True, slots=True)
class RollAllocationResult:
    contract_id: str
    target_weight: Decimal
    theoretical_quantity: Decimal
    rounded_quantity: Decimal
    target_exposure: Decimal
    actual_exposure: Decimal
    residual_exposure: Decimal
    rounding_policy: str


@dataclass(frozen=True, slots=True)
class ContractExposureSpec:
    contract_id: str
    exposure_per_contract: Decimal
    exposure_basis: RollExposureBasis = RollExposureBasis.CONTRACT_COUNT
    unit: str = "contract"
    currency: str | None = None
    lot_size: Decimal = Decimal(1)
    known_at: UTCTimestamp | None = None
    version: str = "1"
    provenance: tuple[object, ...] = ()

    def __post_init__(self):
        identifier(self.contract_id)
        identifier(self.unit)
        identifier(self.version)
        for name in ("exposure_per_contract", "lot_size"):
            object.__setattr__(self, name, number(getattr(self, name)))
        if self.exposure_per_contract <= 0 or self.lot_size <= 0:
            raise InvalidRollSpecification("Exposure and lot size must be positive.")
        object.__setattr__(
            self, "exposure_basis", RollExposureBasis.from_wire(self.exposure_basis)
        )
        object.__setattr__(self, "provenance", freeze_provenance(self.provenance))
        if self.known_at is not None:
            object.__setattr__(self, "known_at", instant(self.known_at))


@dataclass(frozen=True, slots=True)
class RollStep:
    step_id: str
    step_index: int
    trade_date: date
    decision_timestamp: UTCTimestamp
    eligible_execution_window: IntervalSet
    previous_weights: tuple[ContractWeight, ...]
    target_weights: tuple[ContractWeight, ...]
    incremental_transfers: tuple[ExposureTransfer, ...]
    residual_exposure: Decimal | None = None
    constraint_results: tuple[ConstraintResult, ...] = ()
    observation_ids: tuple[str, ...] = ()
    status: RollStepStatus = RollStepStatus.PLANNED

    def __post_init__(self):
        identifier(self.step_id)
        positive_integer(self.step_index)
        if type(self.trade_date) is not date:
            raise TypeError("trade_date must be a date.")
        object.__setattr__(self, "decision_timestamp", instant(self.decision_timestamp))
        for name in (
            "previous_weights",
            "target_weights",
            "incremental_transfers",
            "constraint_results",
            "observation_ids",
        ):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        object.__setattr__(self, "status", RollStepStatus.from_wire(self.status))


@dataclass(frozen=True, slots=True)
class RollSchedule:
    schedule_id: str
    strategy_id: str
    strategy_version: str
    outgoing_contracts: tuple[str, ...]
    incoming_contracts: tuple[str, ...]
    exposure_basis: RollExposureBasis
    initial_weights: tuple[ContractWeight, ...]
    terminal_weights: tuple[ContractWeight, ...]
    steps: tuple[RollStep, ...]
    start_timestamp: UTCTimestamp
    end_timestamp: UTCTimestamp
    hard_deadline: UTCTimestamp | None
    as_of: UTCTimestamp
    calendar_versions: tuple[str, ...] = ()
    lifecycle_versions: tuple[str, ...] = ()
    status: RollScheduleStatus = RollScheduleStatus.PLANNED
    warnings: tuple[str, ...] = ()
    provenance: tuple[object, ...] = ()
    revision: int = 1
    supersedes: str | None = None
    recorded_at: UTCTimestamp | None = None
    trace: tuple[object, ...] = ()
    strategy_spec: RollStrategySpec | None = None
    transition_kind: str = "listed_contract_roll"
    content_hash: str = field(init=False)

    def __post_init__(self):
        for name in ("schedule_id", "strategy_id", "strategy_version"):
            identifier(getattr(self, name))
        for name in (
            "outgoing_contracts",
            "incoming_contracts",
            "initial_weights",
            "terminal_weights",
            "steps",
            "calendar_versions",
            "lifecycle_versions",
            "warnings",
            "trace",
        ):
            object.__setattr__(self, name, _freeze(tuple(getattr(self, name))))
        object.__setattr__(self, "provenance", freeze_provenance(self.provenance))
        if self.transition_kind not in (
            "listed_contract_roll",
            "contractual_exposure_transition",
            "mixed_instrument_transition",
        ):
            raise InvalidRollSpecification("Unknown instrument transition kind.")
        for name in (
            "start_timestamp",
            "end_timestamp",
            "hard_deadline",
            "as_of",
            "recorded_at",
        ):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, instant(getattr(self, name)))
        object.__setattr__(
            self, "exposure_basis", RollExposureBasis.from_wire(self.exposure_basis)
        )
        object.__setattr__(self, "status", RollScheduleStatus.from_wire(self.status))
        positive_integer(self.revision)
        if self.status == RollScheduleStatus.COMPLETED:
            raise InvalidRollSpecification(
                "A calendar plan cannot assert completion; derive actual state from external fills."
            )
        if self.strategy_spec is not None and (
            not isinstance(self.strategy_spec, RollStrategySpec)
            or (self.strategy_spec.strategy_id, self.strategy_spec.version)
            != (self.strategy_id, self.strategy_version)
        ):
            raise InvalidRollSpecification(
                "Embedded strategy identity/version differs from its schedule."
            )
        if self.start_timestamp > self.end_timestamp:
            raise InvalidRollSpecification("Schedule range is reversed.")
        object.__setattr__(self, "content_hash", roll_hash(self))


@dataclass(frozen=True, slots=True)
class RollFill:
    step_id: str
    filled_fraction: Decimal
    filled_at: UTCTimestamp
    recorded_at: UTCTimestamp
    fill_id: str

    def __post_init__(self):
        identifier(self.step_id)
        identifier(self.fill_id)
        object.__setattr__(self, "filled_fraction", number(self.filled_fraction))
        if not 0 <= self.filled_fraction <= 1:
            raise InvalidRollSpecification("Fill fraction must lie in [0,1].")
        for name in ("filled_at", "recorded_at"):
            object.__setattr__(self, name, instant(getattr(self, name)))
        if self.recorded_at < self.filled_at:
            raise InvalidRollSpecification(
                "A fill cannot be recorded before it occurred."
            )


@dataclass(frozen=True, slots=True)
class RollExecutionSchedule:
    contract_id: str
    intervals: IntervalSet
    as_of: UTCTimestamp
    recorded_as_of: UTCTimestamp
    calendar_version: str
    registry_hash: str
    timezone_version: str

    def __post_init__(self):
        from ..types import TimeInterval

        for name in (
            "contract_id",
            "calendar_version",
            "registry_hash",
            "timezone_version",
        ):
            identifier(getattr(self, name))
        for name in ("as_of", "recorded_as_of"):
            object.__setattr__(self, name, instant(getattr(self, name)))
        if not isinstance(self.intervals, IntervalSet) or any(
            not isinstance(i, TimeInterval) for i in self.intervals.intervals
        ):
            raise InvalidRollSpecification(
                "Roll execution schedule requires absolute intervals."
            )
