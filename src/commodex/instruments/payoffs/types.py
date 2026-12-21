"""Shared immutable core data structures for contractual commodity payoffs (Section 3.2).

Reuses compatible types from Core (``UTCTimestamp``, ``RoundingMode``,
``EffectivePeriod``, ``PhysicalQuantity``), Base (``PayoffReference``, ``LegId``,
``InstrumentConstraint``, ``BasePayoffRequirement``), and Observables
(``ObservableReference``, ``ObservationRequirement``, ``ObservationContext``,
``ObservationSnapshot``) rather than creating incompatible parallel definitions.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    from .expressions.base import ExpressionNode

from ...core.calendar.types import UTCTimestamp
from ...core.conventions.enums import RoundingMode
from ...core.conventions.types import EffectivePeriod
from ...core.units.types import PhysicalQuantity
from ..base.types import (
    InstrumentConstraint,
    LegId,
    PayoffReference,
    PayoffRequirement as BasePayoffRequirement,
)
from ..observables.requirements import ObservationRequirement
from ..observables.snapshots.snapshot import ObservationSnapshot as SealedObservationSnapshot
from ..observables.types import (
    ObservableReference,
    ObservationContext,
    ObservationSnapshot as CoreObservationSnapshot,
)
from ..specifications.identifiers import _text
from .enums import (
    BoundaryTreatment,
    EvaluationMode,
    EvaluationStatus,
    ExerciseTreatment,
    NumericalBackend,
    ObservationTreatment,
    PayoffDependencyType,
    PayoffLinearity,
    PayoffOutcomeType,
    PayoffRight,
    PayoffType,
    QuantityTreatment,
)

__all__ = (
    # Reused types
    "PayoffReference",
    "BasePayoffRequirement",
    "LegId",
    "RoundingMode",
    # All 20 Section 3.2 core payoff types
    "PayoffId",
    "PayoffDefinition",
    "PayoffContext",
    "PayoffParameters",
    "ExerciseDecision",
    "PayoffResult",
    "PayoffComponent",
    "PayoffLeg",
    "PayoffRequirement",
    "PayoffDependency",
    "PayoffExpression",
    "PayoffCondition",
    "PayoffVariable",
    "PayoffState",
    "PayoffConstraint",
    "PayoffAdjustment",
    "PayoffEvaluationTrace",
    "PayoffNumericalPolicy",
    "PayoffSnapshot",
    "PayoffBatchResult",
    "PayoffMetadata",
)

ObservationSnapshotLike = SealedObservationSnapshot | CoreObservationSnapshot


class PayoffId(str):
    """Canonical validated identifier for a contractual payoff definition."""

    __slots__ = ()

    def __new__(cls, value: str) -> Self:
        return super().__new__(cls, _text(value, "PayoffId"))


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _opt_decimal(value: Decimal | int | str | None, name: str) -> Decimal | None:
    if value is None:
        return None
    return _exact_decimal(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _normalize_currency(code: str | None, name: str = "currency") -> str | None:
    if code is None:
        return None
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


def _freeze_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(k): _freeze_value(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_value(v) for v in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze_value(v) for v in value)
    return value


def _freeze_mapping(meta: Mapping[str, Any] | None, name: str = "mapping") -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    if not isinstance(meta, Mapping):
        raise TypeError(f"{name} must be a Mapping or None")
    return MappingProxyType(
        {str(k): _freeze_value(v) for k, v in sorted(meta.items(), key=lambda kv: str(kv[0]))}
    )


def _sha256_payload(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Metadata & Numerical Policy
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffMetadata:
    """Provenance and descriptive metadata attached to a payoff definition."""

    description: str = ""
    tags: tuple[str, ...] = ()
    author: str | None = None
    source_reference: str | None = None
    source_type: str | None = None
    methodology_reference: str | None = None
    documentation_reference: str | None = None
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        for name in ("source_type", "methodology_reference"):
            object.__setattr__(self, name, _opt_text(getattr(self, name), name))
        if not isinstance(self.description, str):
            raise TypeError("description must be a str")
        object.__setattr__(self, "tags", tuple(_text(t, "tag") for t in self.tags))
        object.__setattr__(self, "author", _opt_text(self.author, "author"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "documentation_reference",
            _opt_text(self.documentation_reference, "documentation_reference"),
        )
        object.__setattr__(self, "attributes", _freeze_mapping(self.attributes, "attributes"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffNumericalPolicy:
    """Precision, rounding, backend, and numerical-domain rules governing evaluation."""

    backend: NumericalBackend | str = NumericalBackend.DECIMAL
    decimal_precision: int = 28
    rounding_mode: RoundingMode | str = RoundingMode.HALF_EVEN
    quantise_decimals: int | None = None
    binary64_parity_tolerance: Decimal = Decimal("1e-12")
    allow_negative_prices: bool = True
    require_finite: bool = True

    def __post_init__(self) -> None:
        be = self.backend if isinstance(self.backend, NumericalBackend) else NumericalBackend(str(self.backend))
        rm = (
            self.rounding_mode
            if isinstance(self.rounding_mode, RoundingMode)
            else RoundingMode(str(self.rounding_mode))
        )
        if isinstance(self.decimal_precision, bool) or not isinstance(self.decimal_precision, int) or self.decimal_precision < 1:
            raise ValueError("decimal_precision must be a positive integer")
        if self.quantise_decimals is not None:
            if isinstance(self.quantise_decimals, bool) or not isinstance(self.quantise_decimals, int) or self.quantise_decimals < 0:
                raise ValueError("quantise_decimals must be a non-negative integer or None")
        tol = _exact_decimal(self.binary64_parity_tolerance, "binary64_parity_tolerance")
        if tol < Decimal("0"):
            raise ValueError("binary64_parity_tolerance must be non-negative")
        if not isinstance(self.allow_negative_prices, bool) or not isinstance(self.require_finite, bool):
            raise TypeError("allow_negative_prices and require_finite must be bools")

        object.__setattr__(self, "backend", be)
        object.__setattr__(self, "rounding_mode", rm)
        object.__setattr__(self, "binary64_parity_tolerance", tol)

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend.value,
            "decimal_precision": self.decimal_precision,
            "rounding_mode": self.rounding_mode.value,
            "quantise_decimals": self.quantise_decimals,
            "binary64_parity_tolerance": str(self.binary64_parity_tolerance),
            "allow_negative_prices": self.allow_negative_prices,
            "require_finite": self.require_finite,
        }


# ---------------------------------------------------------------------------
# Expressions, Variables, Conditions, Constraints & Adjustments
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffVariable:
    """Named external observation or derived variable consumed by a payoff."""

    name: str
    observable_reference: ObservableReference | None = None
    variable_kind: str = "observable"
    unit: str | None = None
    currency: str | None = None
    default_value: Decimal | None = None
    required: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        if self.observable_reference is not None and not isinstance(self.observable_reference, ObservableReference):
            raise TypeError("observable_reference must be an ObservableReference or None")
        object.__setattr__(self, "variable_kind", _text(self.variable_kind, "variable_kind"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "default_value", _opt_decimal(self.default_value, "default_value"))
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffCondition:
    """Contractually defined predicate or trigger gating a payoff or component."""

    condition_id: str
    expression: str
    boundary_treatment: BoundaryTreatment | str = BoundaryTreatment.INCLUSIVE
    observation_treatment: ObservationTreatment | str = ObservationTreatment.DISCRETE
    description: str | None = None
    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "condition_id", _text(self.condition_id, "condition_id"))
        object.__setattr__(self, "expression", _text(self.expression, "expression"))
        bt = (
            self.boundary_treatment
            if isinstance(self.boundary_treatment, BoundaryTreatment)
            else BoundaryTreatment(str(self.boundary_treatment))
        )
        ot = (
            self.observation_treatment
            if isinstance(self.observation_treatment, ObservationTreatment)
            else ObservationTreatment(str(self.observation_treatment))
        )
        object.__setattr__(self, "boundary_treatment", bt)
        object.__setattr__(self, "observation_treatment", ot)
        object.__setattr__(self, "description", _opt_text(self.description, "description"))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffExpression:
    """Declarative mathematical payoff expression over named :class:`PayoffVariable` inputs."""

    expression_id: str
    formula: str | None = None
    root: ExpressionNode | None = None
    variables: tuple[PayoffVariable, ...] = ()
    conditions: tuple[PayoffCondition, ...] = ()
    output_unit: str | None = None
    output_currency: str | None = None
    version: str = "1.0"

    def __post_init__(self) -> None:
        object.__setattr__(self, "expression_id", _text(self.expression_id, "expression_id"))
        if self.root is not None:
            from .expressions.base import ExpressionNode
            if not isinstance(self.root, ExpressionNode):
                raise TypeError("root must be a declarative ExpressionNode")
            if self.formula is None:
                object.__setattr__(self, "formula", self.root.to_symbolic())
        object.__setattr__(self, "formula", _text(self.formula, "formula"))
        vars_t = tuple(self.variables)
        for v in vars_t:
            if not isinstance(v, PayoffVariable):
                raise TypeError("All variables must be PayoffVariable instances")
        conds_t = tuple(self.conditions)
        for c in conds_t:
            if not isinstance(c, PayoffCondition):
                raise TypeError("All conditions must be PayoffCondition instances")
        object.__setattr__(self, "variables", vars_t)
        object.__setattr__(self, "conditions", conds_t)
        object.__setattr__(self, "output_unit", _opt_text(self.output_unit, "output_unit"))
        object.__setattr__(self, "output_currency", _normalize_currency(self.output_currency, "output_currency"))
        object.__setattr__(self, "version", _text(self.version, "version"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffConstraint:
    """Contractual mathematical or operational constraint (interoperable with Base ``InstrumentConstraint``)."""

    constraint_id: str
    constraint_type: str
    target_reference: str | None = None
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    unit: str | None = None
    currency: str | None = None
    boundary_treatment: BoundaryTreatment | str = BoundaryTreatment.INCLUSIVE
    base_constraint: InstrumentConstraint | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "constraint_id", _text(self.constraint_id, "constraint_id"))
        object.__setattr__(self, "constraint_type", _text(self.constraint_type, "constraint_type"))
        object.__setattr__(self, "target_reference", _opt_text(self.target_reference, "target_reference"))
        lo = _opt_decimal(self.lower_bound, "lower_bound")
        hi = _opt_decimal(self.upper_bound, "upper_bound")
        if lo is not None and hi is not None and hi < lo:
            raise ValueError(f"upper_bound ({hi}) cannot be less than lower_bound ({lo})")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "upper_bound", hi)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        bt = (
            self.boundary_treatment
            if isinstance(self.boundary_treatment, BoundaryTreatment)
            else BoundaryTreatment(str(self.boundary_treatment))
        )
        object.__setattr__(self, "boundary_treatment", bt)
        if self.base_constraint is not None and not isinstance(self.base_constraint, InstrumentConstraint):
            raise TypeError("base_constraint must be an InstrumentConstraint or None")
        object.__setattr__(self, "description", _opt_text(self.description, "description"))

    @classmethod
    def from_instrument_constraint(cls, constraint: InstrumentConstraint) -> PayoffConstraint:
        if not isinstance(constraint, InstrumentConstraint):
            raise TypeError("constraint must be an InstrumentConstraint")
        return cls(
            constraint_id=constraint.constraint_id,
            constraint_type=constraint.constraint_type,
            target_reference=constraint.target_reference,
            lower_bound=constraint.lower_bound if constraint.lower_bound is not None else constraint.min_value,
            upper_bound=constraint.upper_bound if constraint.upper_bound is not None else constraint.max_value,
            unit=constraint.unit,
            currency=constraint.currency,
            base_constraint=constraint,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffAdjustment:
    """Explicit contractual adjustment applied to a payoff outcome (e.g. cap, floor, quality premium, FX fee)."""

    adjustment_id: str
    adjustment_type: str
    amount: Decimal | None = None
    multiplier: Decimal | None = None
    unit: str | None = None
    currency: str | None = None
    reason: str = ""
    applied_before_rounding: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "adjustment_id", _text(self.adjustment_id, "adjustment_id"))
        object.__setattr__(self, "adjustment_type", _text(self.adjustment_type, "adjustment_type"))
        amt = _opt_decimal(self.amount, "amount")
        mul = _opt_decimal(self.multiplier, "multiplier")
        if amt is None and mul is None:
            raise ValueError("PayoffAdjustment requires at least one of amount or multiplier")
        object.__setattr__(self, "amount", amt)
        object.__setattr__(self, "multiplier", mul)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a str")
        if not isinstance(self.applied_before_rounding, bool):
            raise TypeError("applied_before_rounding must be a bool")


# ---------------------------------------------------------------------------
# Requirements, Dependencies, Components, Legs & Definition
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffRequirement:
    """Required input or contractual observation needed to evaluate a payoff."""

    requirement_id: str
    input_name: str
    observation_requirement: ObservationRequirement | None = None
    variable: PayoffVariable | None = None
    required: bool = True
    unit: str | None = None
    currency: str | None = None
    base_payoff_requirement: BasePayoffRequirement | None = None
    kind: str | None = None
    version: str | None = None
    detail: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "input_name", _text(self.input_name, "input_name"))
        if self.observation_requirement is not None and not isinstance(
            self.observation_requirement, ObservationRequirement
        ):
            raise TypeError("observation_requirement must be an ObservationRequirement or None")
        if self.variable is not None and not isinstance(self.variable, PayoffVariable):
            raise TypeError("variable must be a PayoffVariable or None")
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        if self.base_payoff_requirement is not None and not isinstance(
            self.base_payoff_requirement, BasePayoffRequirement
        ):
            raise TypeError("base_payoff_requirement must be a BasePayoffRequirement or None")
        kind = self.kind or (self.variable.variable_kind if self.variable else None)
        if kind is None and self.observation_requirement:
            obs = self.observation_requirement
            if obs.category == "path_observations":
                kind = "observation_path"
            elif obs.observation_schedule_reference or len(obs.effective_keys) > 1:
                kind = "observation_series"
            else:
                kind = "observable"
        object.__setattr__(self, "kind", _text(kind or "input", "kind"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(self, "detail", _opt_text(self.detail, "detail"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffDependency:
    """External definition, payoff, observable, calendar, or convention dependency."""

    dependency_id: str
    dependency_kind: str
    target_reference: str
    version: str | None = None
    required: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "dependency_id", _text(self.dependency_id, "dependency_id"))
        object.__setattr__(self, "dependency_kind", _text(self.dependency_kind, "dependency_kind"))
        object.__setattr__(self, "target_reference", _text(self.target_reference, "target_reference"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffComponent:
    """Individual economic component participating in a composite or multi-part payoff."""

    component_id: str
    payoff_reference: PayoffReference
    weight: Decimal = Decimal("1")
    sign: int = 1
    outcome_type: PayoffOutcomeType | str = PayoffOutcomeType.CASH
    condition: PayoffCondition | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "component_id", _text(self.component_id, "component_id"))
        if not isinstance(self.payoff_reference, PayoffReference):
            raise TypeError("payoff_reference must be a PayoffReference")
        object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))
        if self.sign not in (1, -1):
            raise ValueError("sign must be +1 or -1")
        ot = (
            self.outcome_type
            if isinstance(self.outcome_type, PayoffOutcomeType)
            else PayoffOutcomeType(str(self.outcome_type))
        )
        object.__setattr__(self, "outcome_type", ot)
        if self.condition is not None and not isinstance(self.condition, PayoffCondition):
            raise TypeError("condition must be a PayoffCondition or None")
        object.__setattr__(self, "label", _opt_text(self.label, "label"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffLeg:
    """Signed contractual payoff leg reusing Base :class:`LegId` and :class:`PayoffReference`."""

    leg_id: LegId | str
    payoff_reference: PayoffReference
    sign: int = 1
    notional_multiplier: Decimal = Decimal("1")
    currency: str | None = None
    unit: str | None = None
    role: str | None = None
    adjustments: tuple[PayoffAdjustment, ...] = ()

    def __post_init__(self) -> None:
        lid = self.leg_id if isinstance(self.leg_id, LegId) else LegId(str(self.leg_id))
        object.__setattr__(self, "leg_id", lid)
        if not isinstance(self.payoff_reference, PayoffReference):
            raise TypeError("payoff_reference must be a PayoffReference")
        if self.sign not in (1, -1):
            raise ValueError("sign must be +1 or -1")
        object.__setattr__(
            self,
            "notional_multiplier",
            _exact_decimal(self.notional_multiplier, "notional_multiplier"),
        )
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "role", _opt_text(self.role, "role"))
        adjs = tuple(self.adjustments)
        for a in adjs:
            if not isinstance(a, PayoffAdjustment):
                raise TypeError("All adjustments must be PayoffAdjustment instances")
        object.__setattr__(self, "adjustments", adjs)


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffDefinition:
    """Immutable contractual payoff definition capturing full taxonomy, structure, and terms."""

    payoff_id: PayoffId | str
    payoff_type: PayoffType | str
    version: str = "1.0"
    linearity: PayoffLinearity | str = PayoffLinearity.LINEAR
    dependency_type: PayoffDependencyType | str = PayoffDependencyType.TERMINAL
    outcome_type: PayoffOutcomeType | str = PayoffOutcomeType.CASH
    right: PayoffRight | str | None = None
    exercise_treatment: ExerciseTreatment | str = ExerciseTreatment.NOT_APPLICABLE
    boundary_treatment: BoundaryTreatment | str = BoundaryTreatment.INCLUSIVE
    observation_treatment: ObservationTreatment | str = ObservationTreatment.DISCRETE
    quantity_treatment: QuantityTreatment | str = QuantityTreatment.FIXED
    currency: str | None = None
    unit: str | None = None
    expression: PayoffExpression | None = None
    components: tuple[PayoffComponent, ...] = ()
    legs: tuple[PayoffLeg, ...] = ()
    requirements: tuple[PayoffRequirement, ...] = ()
    dependencies: tuple[PayoffDependency, ...] = ()
    constraints: tuple[PayoffConstraint, ...] = ()
    adjustments: tuple[PayoffAdjustment, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    effective_period: EffectivePeriod | None = None
    metadata: PayoffMetadata | None = None

    def __post_init__(self) -> None:
        pid = self.payoff_id if isinstance(self.payoff_id, PayoffId) else PayoffId(str(self.payoff_id))
        ptype = self.payoff_type if isinstance(self.payoff_type, PayoffType) else PayoffType(str(self.payoff_type))
        lin = self.linearity if isinstance(self.linearity, PayoffLinearity) else PayoffLinearity(str(self.linearity))
        dep_t = (
            self.dependency_type
            if isinstance(self.dependency_type, PayoffDependencyType)
            else PayoffDependencyType(str(self.dependency_type))
        )
        out_t = (
            self.outcome_type
            if isinstance(self.outcome_type, PayoffOutcomeType)
            else PayoffOutcomeType(str(self.outcome_type))
        )
        right = (
            None
            if self.right is None
            else (self.right if isinstance(self.right, PayoffRight) else PayoffRight(str(self.right)))
        )
        ex_t = (
            self.exercise_treatment
            if isinstance(self.exercise_treatment, ExerciseTreatment)
            else ExerciseTreatment(str(self.exercise_treatment))
        )
        b_t = (
            self.boundary_treatment
            if isinstance(self.boundary_treatment, BoundaryTreatment)
            else BoundaryTreatment(str(self.boundary_treatment))
        )
        obs_t = (
            self.observation_treatment
            if isinstance(self.observation_treatment, ObservationTreatment)
            else ObservationTreatment(str(self.observation_treatment))
        )
        q_t = (
            self.quantity_treatment
            if isinstance(self.quantity_treatment, QuantityTreatment)
            else QuantityTreatment(str(self.quantity_treatment))
        )

        object.__setattr__(self, "payoff_id", pid)
        object.__setattr__(self, "payoff_type", ptype)
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(self, "linearity", lin)
        object.__setattr__(self, "dependency_type", dep_t)
        object.__setattr__(self, "outcome_type", out_t)
        object.__setattr__(self, "right", right)
        object.__setattr__(self, "exercise_treatment", ex_t)
        object.__setattr__(self, "boundary_treatment", b_t)
        object.__setattr__(self, "observation_treatment", obs_t)
        object.__setattr__(self, "quantity_treatment", q_t)
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        if self.expression is not None and not isinstance(self.expression, PayoffExpression):
            raise TypeError("expression must be a PayoffExpression or None")
        object.__setattr__(self, "components", tuple(self.components))
        object.__setattr__(self, "legs", tuple(self.legs))
        object.__setattr__(self, "requirements", tuple(self.requirements))
        object.__setattr__(self, "dependencies", tuple(self.dependencies))
        object.__setattr__(self, "constraints", tuple(self.constraints))
        object.__setattr__(self, "adjustments", tuple(self.adjustments))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod or None")
        if self.metadata is not None and not isinstance(self.metadata, PayoffMetadata):
            raise TypeError("metadata must be a PayoffMetadata or None")

    def to_reference(self) -> PayoffReference:
        """Create a Base-compatible :class:`PayoffReference` pointing to this definition."""
        return PayoffReference(
            payoff_id=str(self.payoff_id),
            payoff_type=self.payoff_type.value,
            version=self.version,
            is_linear=self.linearity in (PayoffLinearity.CONSTANT, PayoffLinearity.LINEAR),
            formula_reference=self.expression.expression_id if self.expression is not None else None,
            currency=self.currency,
            unit=self.unit,
            parameters=dict(self.parameters),
        )


# ---------------------------------------------------------------------------
# Runtime Evaluation State, Context, Trace, Result, Snapshot & Batch Result
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffState:
    """Immutable contractual state carried across steps of a path- or state-dependent payoff."""

    state_id: str
    as_of: datetime
    step_index: int = 0
    cumulative_quantity: Decimal | None = None
    inventory_level: Decimal | None = None
    exercise_count: int = 0
    barrier_triggered: bool | None = None
    values: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_id", _text(self.state_id, "state_id"))
        object.__setattr__(self, "as_of", _req_utc(self.as_of, "as_of"))
        if isinstance(self.step_index, bool) or not isinstance(self.step_index, int) or self.step_index < 0:
            raise ValueError("step_index must be a non-negative integer")
        object.__setattr__(self, "cumulative_quantity", _opt_decimal(self.cumulative_quantity, "cumulative_quantity"))
        object.__setattr__(self, "inventory_level", _opt_decimal(self.inventory_level, "inventory_level"))
        if isinstance(self.exercise_count, bool) or not isinstance(self.exercise_count, int) or self.exercise_count < 0:
            raise ValueError("exercise_count must be a non-negative integer")
        if self.barrier_triggered is not None and not isinstance(self.barrier_triggered, bool):
            raise TypeError("barrier_triggered must be a bool or None")
        object.__setattr__(self, "values", _freeze_mapping(self.values, "values"))
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffEvaluationTrace:
    """Immutable audit trail explaining how a payoff outcome was computed."""

    payoff_id: PayoffId | str
    payoff_fingerprint: str
    evaluation_time: datetime
    mode: EvaluationMode | str
    numerical_policy: PayoffNumericalPolicy
    inputs_used: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    intermediate_values: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    applied_adjustments: tuple[PayoffAdjustment, ...] = ()
    applied_constraints: tuple[str, ...] = ()
    observation_snapshot_id: str | None = None
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        pid = self.payoff_id if isinstance(self.payoff_id, PayoffId) else PayoffId(str(self.payoff_id))
        object.__setattr__(self, "payoff_id", pid)
        object.__setattr__(self, "payoff_fingerprint", _text(self.payoff_fingerprint, "payoff_fingerprint"))
        object.__setattr__(self, "evaluation_time", _req_utc(self.evaluation_time, "evaluation_time"))
        m = self.mode if isinstance(self.mode, EvaluationMode) else EvaluationMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        if not isinstance(self.numerical_policy, PayoffNumericalPolicy):
            raise TypeError("numerical_policy must be a PayoffNumericalPolicy")
        object.__setattr__(self, "inputs_used", _freeze_mapping(self.inputs_used, "inputs_used"))
        object.__setattr__(
            self,
            "intermediate_values",
            _freeze_mapping(self.intermediate_values, "intermediate_values"),
        )
        object.__setattr__(self, "applied_adjustments", tuple(self.applied_adjustments))
        object.__setattr__(self, "applied_constraints", tuple(str(c) for c in self.applied_constraints))
        object.__setattr__(self, "observation_snapshot_id", _opt_text(self.observation_snapshot_id, "observation_snapshot_id"))
        object.__setattr__(self, "diagnostics", tuple(str(d) for d in self.diagnostics))


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffResult:
    """Immutable evaluated contractual payoff outcome (never coercing unresolved inputs to zero)."""

    payoff_id: PayoffId | str
    status: EvaluationStatus | str
    outcome_type: PayoffOutcomeType | str = PayoffOutcomeType.CASH
    mode: EvaluationMode | str = EvaluationMode.REALISED
    value: Decimal | None = None
    quantity: PhysicalQuantity | Decimal | None = None
    currency: str | None = None
    unit: str | None = None
    component_results: tuple[PayoffResult, ...] = ()
    resulting_state: PayoffState | None = None
    adjustments: tuple[PayoffAdjustment, ...] = ()
    unresolved_requirements: tuple[str, ...] = ()
    trace: PayoffEvaluationTrace | None = None
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        pid = self.payoff_id if isinstance(self.payoff_id, PayoffId) else PayoffId(str(self.payoff_id))
        st = self.status if isinstance(self.status, EvaluationStatus) else EvaluationStatus(str(self.status))
        ot = (
            self.outcome_type
            if isinstance(self.outcome_type, PayoffOutcomeType)
            else PayoffOutcomeType(str(self.outcome_type))
        )
        m = self.mode if isinstance(self.mode, EvaluationMode) else EvaluationMode(str(self.mode))
        val = _opt_decimal(self.value, "value")
        qty = self.quantity
        if qty is not None and not isinstance(qty, PhysicalQuantity):
            qty = _exact_decimal(qty, "quantity")

        object.__setattr__(self, "payoff_id", pid)
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "outcome_type", ot)
        object.__setattr__(self, "mode", m)
        object.__setattr__(self, "value", val)
        object.__setattr__(self, "quantity", qty)
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        comps = tuple(self.component_results)
        for c in comps:
            if not isinstance(c, PayoffResult):
                raise TypeError("All component_results must be PayoffResult instances")
        object.__setattr__(self, "component_results", comps)
        if self.resulting_state is not None and not isinstance(self.resulting_state, PayoffState):
            raise TypeError("resulting_state must be a PayoffState or None")
        object.__setattr__(self, "adjustments", tuple(self.adjustments))
        object.__setattr__(self, "unresolved_requirements", tuple(str(r) for r in self.unresolved_requirements))
        if self.trace is not None and not isinstance(self.trace, PayoffEvaluationTrace):
            raise TypeError("trace must be a PayoffEvaluationTrace or None")
        object.__setattr__(self, "diagnostics", tuple(str(d) for d in self.diagnostics))

    @property
    def is_complete(self) -> bool:
        return self.status is EvaluationStatus.COMPLETE


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffSnapshot:
    """Reproducible evaluation environment binding payoff definition, observations, state, and policies."""

    snapshot_id: str
    payoff_definition: PayoffDefinition
    payoff_fingerprint: str
    evaluation_time: datetime
    implementation_version: str
    numerical_policy: PayoffNumericalPolicy = field(default_factory=PayoffNumericalPolicy)
    observation_snapshot: ObservationSnapshotLike | None = None
    observation_snapshot_id: str | None = None
    state: PayoffState | None = None
    exercise_decisions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    fingerprint: str = ""

    def __post_init__(self) -> None:
        sid = _text(self.snapshot_id, "snapshot_id")
        if not isinstance(self.payoff_definition, PayoffDefinition):
            raise TypeError("payoff_definition must be a PayoffDefinition")
        pfp = _text(self.payoff_fingerprint, "payoff_fingerprint")
        et = _req_utc(self.evaluation_time, "evaluation_time")
        impl = _text(self.implementation_version, "implementation_version")
        if not isinstance(self.numerical_policy, PayoffNumericalPolicy):
            raise TypeError("numerical_policy must be a PayoffNumericalPolicy")
        if self.observation_snapshot is not None and not isinstance(
            self.observation_snapshot, (SealedObservationSnapshot, CoreObservationSnapshot)
        ):
            raise TypeError("observation_snapshot must be an ObservationSnapshot or None")
        obs_sid = _opt_text(self.observation_snapshot_id, "observation_snapshot_id")
        if obs_sid is None and self.observation_snapshot is not None:
            obs_sid = self.observation_snapshot.snapshot_id
        if self.state is not None and not isinstance(self.state, PayoffState):
            raise TypeError("state must be a PayoffState or None")
        ex_dec = _freeze_mapping(self.exercise_decisions, "exercise_decisions")

        object.__setattr__(self, "snapshot_id", sid)
        object.__setattr__(self, "payoff_fingerprint", pfp)
        object.__setattr__(self, "evaluation_time", et)
        object.__setattr__(self, "implementation_version", impl)
        object.__setattr__(self, "observation_snapshot_id", obs_sid)
        object.__setattr__(self, "exercise_decisions", ex_dec)

        fp = _opt_text(self.fingerprint, "fingerprint") if self.fingerprint else None
        if fp is None:
            fp = _sha256_payload(
                {
                    "payoff_id": str(self.payoff_definition.payoff_id),
                    "payoff_fingerprint": pfp,
                    "evaluation_time": et.isoformat(),
                    "implementation_version": impl,
                    "numerical_policy": self.numerical_policy.to_dict(),
                    "observation_snapshot_id": obs_sid,
                    "state_id": self.state.state_id if self.state is not None else None,
                    "exercise_decisions": dict(ex_dec),
                }
            )
        object.__setattr__(self, "fingerprint", fp)


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffBatchResult:
    """Immutable container for multiple payoff evaluation outcomes."""

    batch_id: str
    evaluation_time: datetime
    mode: EvaluationMode | str = EvaluationMode.REALISED
    results: tuple[PayoffResult, ...] = ()
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "batch_id", _text(self.batch_id, "batch_id"))
        object.__setattr__(self, "evaluation_time", _req_utc(self.evaluation_time, "evaluation_time"))
        m = self.mode if isinstance(self.mode, EvaluationMode) else EvaluationMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        res = tuple(self.results)
        for r in res:
            if not isinstance(r, PayoffResult):
                raise TypeError("All results must be PayoffResult instances")
        object.__setattr__(self, "results", res)
        object.__setattr__(self, "diagnostics", tuple(str(d) for d in self.diagnostics))

    @property
    def complete_count(self) -> int:
        return sum(1 for r in self.results if r.status is EvaluationStatus.COMPLETE)

    @property
    def partial_count(self) -> int:
        return sum(1 for r in self.results if r.status is EvaluationStatus.PARTIAL)

    @property
    def unresolved_count(self) -> int:
        return sum(1 for r in self.results if r.status is EvaluationStatus.UNRESOLVED)

    @property
    def invalid_count(self) -> int:
        return sum(1 for r in self.results if r.status is EvaluationStatus.INVALID)

    @property
    def all_complete(self) -> bool:
        return bool(self.results) and self.complete_count == len(self.results)


def __getattr__(name: str) -> Any:
    if name in ("PayoffContext", "PayoffParameters", "ExerciseDecision"):
        from . import context as _ctx

        return getattr(_ctx, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
