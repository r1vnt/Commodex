"""Reusable contractual feasibility constraints and evaluation for Commodex instruments (Section 23).

Defines and evaluates contractual feasibility across all 16 commodity constraint
categories (minimum/maximum/cumulative quantity, rate, inventory, ramp,
frequency, duration, location, grade, availability, price, currency, temporal,
conditional, and state-dependent).

Critically preserves the four-valued evaluation model (``SATISFIED``,
``VIOLATED``, ``INDETERMINATE``, ``NOT_APPLICABLE``): missing measurements
(such as a missing inventory reading) produce ``INDETERMINATE`` rather than
silently satisfying the constraint.

This module evaluates contractual feasibility only; optimisation belongs
downstream.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...core.calendar.types import DateRange
from ...core.conventions.types import EffectivePeriod
from ...core.units.conversions import convert as convert_unit
from ...core.units.registry import Quantity, parse_unit
from ...core.units.types import PhysicalQuantity
from ..specifications.quantity.trade_size import validate_trade_size
from ..specifications.contractual.validation import validate_contractual_specification
from ..specifications.identifiers import _text
from .base import BaseInstrument, CompositeInstrument
from .context import _coerce_date, _coerce_decimal, _opt_text
from .contract import InstrumentContract
from .enums import ValidationSeverity
from .types import (
    InstrumentConstraint,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    _encode_value,
)
from .underlying import _classify_unit_dimension

__all__ = (
    "validate_contractual_specification",
    "validate_trade_size",
    # Section 23.1, 23.2, 23.4 — Enums & Models
    "ConstraintType",
    "ConstraintEvaluationStatus",
    "InstrumentConstraint",
    "ConstraintEvaluationResult",
    "ConstraintBatchEvaluation",
    # Section 23.3 — All 8 required public functions
    "validate_constraint",
    "evaluate_constraint",
    "evaluate_constraints",
    "get_active_constraints",
    "combine_constraints",
    "intersect_constraints",
    "detect_incompatible_constraints",
    "get_constraint_violations",
)


# ---------------------------------------------------------------------------
# Section 23.1 & 23.4 — Constraint Categories (16) & Evaluation Statuses (4)
# ---------------------------------------------------------------------------


class ConstraintType(StrEnum):
    """All 16 contractual feasibility constraint categories (Section 23.1)."""

    MINIMUM_QUANTITY = "minimum_quantity"
    MAXIMUM_QUANTITY = "maximum_quantity"
    CUMULATIVE_QUANTITY = "cumulative_quantity"
    RATE = "rate"
    INVENTORY = "inventory"
    RAMP = "ramp"
    FREQUENCY = "frequency"
    DURATION = "duration"
    LOCATION = "location"
    GRADE = "grade"
    AVAILABILITY = "availability"
    PRICE = "price"
    CURRENCY = "currency"
    TEMPORAL = "temporal"
    CONDITIONAL = "conditional"
    STATE_DEPENDENT = "state_dependent"


class ConstraintEvaluationStatus(StrEnum):
    """Four-valued contractual feasibility evaluation outcome (Section 23.4)."""

    SATISFIED = "satisfied"
    VIOLATED = "violated"
    INDETERMINATE = "indeterminate"
    NOT_APPLICABLE = "not_applicable"


_CONSTRAINT_ALIASES: dict[str, ConstraintType] = {
    "min_quantity": ConstraintType.MINIMUM_QUANTITY,
    "max_quantity": ConstraintType.MAXIMUM_QUANTITY,
    "daily_quantity": ConstraintType.MAXIMUM_QUANTITY,
    "annual_contract_quantity": ConstraintType.CUMULATIVE_QUANTITY,
    "quantity_cap": ConstraintType.MAXIMUM_QUANTITY,
    "quantity_floor": ConstraintType.MINIMUM_QUANTITY,
    "swing": ConstraintType.CUMULATIVE_QUANTITY,
    "flow_rate": ConstraintType.RATE,
    "storage_inventory": ConstraintType.INVENTORY,
    "ramp_rate": ConstraintType.RAMP,
    "exercise_frequency": ConstraintType.FREQUENCY,
    "service_duration": ConstraintType.DURATION,
    "delivery_location": ConstraintType.LOCATION,
    "quality": ConstraintType.GRADE,
    "operating_period": ConstraintType.AVAILABILITY,
    "price_cap": ConstraintType.PRICE,
    "price_floor": ConstraintType.PRICE,
    "price_collar": ConstraintType.PRICE,
    "settlement_currency": ConstraintType.CURRENCY,
    "exercise_window": ConstraintType.TEMPORAL,
}

_NON_NEGATIVE_NUMERIC_TYPES: frozenset[ConstraintType] = frozenset(
    {
        ConstraintType.MINIMUM_QUANTITY,
        ConstraintType.MAXIMUM_QUANTITY,
        ConstraintType.CUMULATIVE_QUANTITY,
        ConstraintType.RATE,
        ConstraintType.INVENTORY,
        ConstraintType.RAMP,
        ConstraintType.FREQUENCY,
        ConstraintType.DURATION,
    }
)

_DISCRETE_SET_TYPES: frozenset[ConstraintType] = frozenset(
    {
        ConstraintType.LOCATION,
        ConstraintType.GRADE,
        ConstraintType.CURRENCY,
    }
)


def _normalise_constraint_type(raw: ConstraintType | str) -> ConstraintType | None:
    if isinstance(raw, ConstraintType):
        return raw
    key = _text(str(raw), "constraint_type").lower()
    if key in _CONSTRAINT_ALIASES:
        return _CONSTRAINT_ALIASES[key]
    try:
        return ConstraintType(key)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class ConstraintEvaluationResult:
    """Deterministic feasibility result for a single contractual constraint."""

    constraint_id: str
    constraint_type: str
    status: ConstraintEvaluationStatus
    observed_value: Any = None
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    unit: str | None = None
    target_reference: str | None = None
    as_of_date: date | None = None
    breach_amount: Decimal | None = None
    enforcement: str = "hard"
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "constraint_id", _text(self.constraint_id, "constraint_id"))
        object.__setattr__(self, "constraint_type", _text(self.constraint_type, "constraint_type").lower())
        st = (
            self.status
            if isinstance(self.status, ConstraintEvaluationStatus)
            else ConstraintEvaluationStatus(str(self.status).strip().lower())
        )
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "lower_bound", _coerce_decimal(self.lower_bound, "lower_bound"))
        object.__setattr__(self, "upper_bound", _coerce_decimal(self.upper_bound, "upper_bound"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "target_reference", _opt_text(self.target_reference, "target_reference"))
        object.__setattr__(self, "as_of_date", _coerce_date(self.as_of_date, "as_of_date"))
        object.__setattr__(self, "breach_amount", _coerce_decimal(self.breach_amount, "breach_amount"))
        object.__setattr__(self, "enforcement", _text(self.enforcement, "enforcement").lower())
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {
            "constraint_id": self.constraint_id,
            "constraint_type": self.constraint_type,
            "status": self.status.value,
            "observed_value": _encode_value(self.observed_value),
            "lower_bound": _encode_value(self.lower_bound),
            "upper_bound": _encode_value(self.upper_bound),
            "unit": self.unit,
            "target_reference": self.target_reference,
            "as_of_date": self.as_of_date.isoformat() if self.as_of_date is not None else None,
            "breach_amount": _encode_value(self.breach_amount),
            "enforcement": self.enforcement,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class ConstraintBatchEvaluation:
    """Aggregated contractual feasibility evaluation across a set of constraints."""

    results: tuple[ConstraintEvaluationResult, ...]
    overall_status: ConstraintEvaluationStatus
    is_feasible: bool

    @property
    def violations(self) -> tuple[ConstraintEvaluationResult, ...]:
        return tuple(r for r in self.results if r.status is ConstraintEvaluationStatus.VIOLATED)

    @property
    def indeterminate(self) -> tuple[ConstraintEvaluationResult, ...]:
        return tuple(r for r in self.results if r.status is ConstraintEvaluationStatus.INDETERMINATE)

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_status": self.overall_status.value,
            "is_feasible": self.is_feasible,
            "results": [r.to_dict() for r in self.results],
        }


# ---------------------------------------------------------------------------
# Internal period, extraction & unit conversion helpers
# ---------------------------------------------------------------------------


def _extract_period_bounds(period: Any) -> tuple[date | None, date | None, bool]:
    """Return ``(start_inclusive, end, end_is_exclusive)`` for a DateRange, EffectivePeriod, or mapping."""
    if period is None:
        return None, None, False
    if isinstance(period, DateRange):
        return period.start, period.end, True
    if isinstance(period, EffectivePeriod):
        return period.effective_from, period.effective_to, False
    if isinstance(period, Mapping):
        if "start" in period and "end" in period:
            return (
                _coerce_date(period["start"], "start"),
                _coerce_date(period["end"], "end"),
                True,
            )
        ef = _coerce_date(period.get("effective_from"), "effective_from")
        et = _coerce_date(period.get("effective_to"), "effective_to")
        return ef, et, False
    ef = getattr(period, "effective_from", None) or getattr(period, "start", None)
    et = getattr(period, "effective_to", None) or getattr(period, "end", None)
    return _coerce_date(ef, "start"), _coerce_date(et, "end"), hasattr(period, "start")


def _date_in_period(d: date, period: Any) -> bool:
    start, end, end_exclusive = _extract_period_bounds(period)
    if start is not None and d < start:
        return False
    if end is not None:
        if end_exclusive and d >= end:
            return False
        if not end_exclusive and d > end:
            return False
    return True


def _periods_overlap(p1: Any, p2: Any) -> bool:
    if p1 is None or p2 is None:
        return True
    s1, e1, ex1 = _extract_period_bounds(p1)
    s2, e2, ex2 = _extract_period_bounds(p2)
    # Normalise exclusive end to inclusive last day for overlap comparison
    from datetime import timedelta

    inc_e1 = (e1 - timedelta(days=1)) if (e1 is not None and ex1) else e1
    inc_e2 = (e2 - timedelta(days=1)) if (e2 is not None and ex2) else e2
    if s1 is not None and inc_e2 is not None and s1 > inc_e2:
        return False
    if s2 is not None and inc_e1 is not None and s2 > inc_e1:
        return False
    return True


def _extract_constraints(
    target: Iterable[InstrumentConstraint] | BaseInstrument | InstrumentContract,
) -> tuple[InstrumentConstraint, ...]:
    if isinstance(target, BaseInstrument):
        out: list[InstrumentConstraint] = list(target.terms.constraints)
        for opt in target.terms.optionalities:
            out.extend(opt.constraints)
        if isinstance(target, CompositeInstrument):
            for comp in target.components:
                out.extend(_extract_constraints(comp))
        return tuple(out)
    if isinstance(target, InstrumentContract):
        out = list(target.terms.constraints)
        for opt in target.terms.optionalities:
            out.extend(opt.constraints)
        if target.instrument is not None:
            out.extend(_extract_constraints(target.instrument))
        return tuple(out)
    return tuple(target)


def _lookup_observed_value(constraint: InstrumentConstraint, values: Any) -> tuple[bool, Any]:
    """Look up observed value in ``values`` mapping (or treat scalar directly as observed)."""
    if values is None:
        return False, None
    if isinstance(values, Mapping):
        for key in (
            constraint.target_reference,
            constraint.constraint_id,
            constraint.constraint_type,
        ):
            if key is not None and key in values:
                val = values[key]
                return (val is not None), val
        return False, None
    return True, values


def _convert_numeric_to_unit(value: Any, target_unit: str | None) -> tuple[Decimal | None, str | None]:
    """Convert observed numeric/PhysicalQuantity to target_unit using Core Units when compatible."""
    if value is None:
        return None, "missing_value"
    if isinstance(value, PhysicalQuantity):
        mag = Decimal(str(value.magnitude))
        src_unit = str(value.units)
        if target_unit is None or src_unit.lower() == target_unit.lower():
            return mag, None
        try:
            converted = convert_unit(value.quantity, target_unit)
            return Decimal(str(converted.magnitude)), None
        except Exception as exc:
            return None, f"unit_conversion_failed:{exc}"
    if isinstance(value, Mapping) and "amount" in value and "unit" in value:
        mag = _coerce_decimal(value["amount"], "amount")
        src_unit = str(value["unit"])
        if mag is None:
            return None, "missing_value"
        if target_unit is None or src_unit.lower() == target_unit.lower():
            return mag, None
        try:
            converted = convert_unit(Quantity(mag, src_unit), target_unit)
            return Decimal(str(converted.magnitude)), None
        except Exception as exc:
            return None, f"unit_conversion_failed:{exc}"
    if isinstance(value, bool):
        return None, "invalid_bool_for_numeric_constraint"
    if isinstance(value, (Decimal, int)):
        return _coerce_decimal(value, "observed_value"), None
    if isinstance(value, str):
        try:
            return _coerce_decimal(value, "observed_value"), None
        except Exception:
            return None, f"non_numeric_value:{value!r}"
    return None, f"unsupported_value_type:{type(value).__name__}"


def _convert_bound_between_units(bound: Decimal, src_unit: str | None, dst_unit: str | None) -> Decimal:
    if src_unit is None or dst_unit is None or src_unit.lower() == dst_unit.lower():
        return bound
    converted = convert_unit(Quantity(bound, src_unit), dst_unit)
    return Decimal(str(converted.magnitude))


# ---------------------------------------------------------------------------
# Section 23.3 — All 8 Required Public Functions
# ---------------------------------------------------------------------------


def validate_constraint(constraint: InstrumentConstraint) -> InstrumentValidationResult:
    """Validate structural completeness and internal consistency of a single constraint."""
    if not isinstance(constraint, InstrumentConstraint):
        raise TypeError("constraint must be an InstrumentConstraint instance")

    issues: list[InstrumentValidationIssue] = []
    norm = _normalise_constraint_type(constraint.constraint_type)

    if norm is None:
        issues.append(
            InstrumentValidationIssue(
                code="UNKNOWN_CONSTRAINT_TYPE",
                message=f"Unrecognised constraint_type {constraint.constraint_type!r}",
                severity=ValidationSeverity.ERROR,
                field_path="constraint_type",
            )
        )
    else:
        # Non-negative physical/operational bounds (PRICE explicitly permits negative commodity prices!)
        if norm in _NON_NEGATIVE_NUMERIC_TYPES:
            if constraint.lower_bound is not None and constraint.lower_bound < 0:
                issues.append(
                    InstrumentValidationIssue(
                        code="NEGATIVE_PHYSICAL_BOUND",
                        message=f"Constraint {constraint.constraint_id!r} ({norm.value}) cannot have negative lower_bound={constraint.lower_bound}",
                        severity=ValidationSeverity.ERROR,
                        field_path="lower_bound",
                    )
                )
            if constraint.upper_bound is not None and constraint.upper_bound < 0:
                issues.append(
                    InstrumentValidationIssue(
                        code="NEGATIVE_PHYSICAL_BOUND",
                        message=f"Constraint {constraint.constraint_id!r} ({norm.value}) cannot have negative upper_bound={constraint.upper_bound}",
                        severity=ValidationSeverity.ERROR,
                        field_path="upper_bound",
                    )
                )
            if constraint.lower_bound is None and constraint.upper_bound is None:
                issues.append(
                    InstrumentValidationIssue(
                        code="NUMERIC_CONSTRAINT_MISSING_BOUNDS",
                        message=f"Constraint {constraint.constraint_id!r} ({norm.value}) defines neither lower_bound nor upper_bound",
                        severity=ValidationSeverity.ERROR,
                        field_path="lower_bound",
                    )
                )

        if norm in _DISCRETE_SET_TYPES and not constraint.allowed_values:
            issues.append(
                InstrumentValidationIssue(
                    code="DISCRETE_CONSTRAINT_EMPTY_ALLOWED_VALUES",
                    message=f"Discrete constraint {constraint.constraint_id!r} ({norm.value}) requires non-empty allowed_values",
                    severity=ValidationSeverity.ERROR,
                    field_path="allowed_values",
                )
            )

        if norm is ConstraintType.CONDITIONAL and not constraint.condition_reference:
            issues.append(
                InstrumentValidationIssue(
                    code="CONDITIONAL_CONSTRAINT_MISSING_CONDITION",
                    message=f"Conditional constraint {constraint.constraint_id!r} requires condition_reference",
                    severity=ValidationSeverity.ERROR,
                    field_path="condition_reference",
                )
            )

        if norm is ConstraintType.STATE_DEPENDENT and not (
            constraint.condition_reference
            or constraint.parameters.get("state_key")
            or constraint.parameters.get("state_schedule")
        ):
            issues.append(
                InstrumentValidationIssue(
                    code="STATE_DEPENDENT_CONSTRAINT_MISSING_STATE_REF",
                    message=f"State-dependent constraint {constraint.constraint_id!r} requires condition_reference, state_key, or state_schedule",
                    severity=ValidationSeverity.ERROR,
                    field_path="condition_reference",
                )
            )

        if norm is ConstraintType.TEMPORAL and constraint.effective_period is None:
            issues.append(
                InstrumentValidationIssue(
                    code="TEMPORAL_CONSTRAINT_MISSING_PERIOD",
                    message=f"Temporal constraint {constraint.constraint_id!r} requires effective_period",
                    severity=ValidationSeverity.ERROR,
                    field_path="effective_period",
                )
            )

    if constraint.unit is not None:
        try:
            parse_unit(constraint.unit)
        except Exception:
            issues.append(
                InstrumentValidationIssue(
                    code="UNREGISTERED_CONSTRAINT_UNIT",
                    message=f"Constraint unit {constraint.unit!r} is not a registered Core Unit",
                    severity=ValidationSeverity.WARNING,
                    field_path="unit",
                )
            )

    return InstrumentValidationResult(
        is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
        issues=tuple(issues),
    )


def evaluate_constraint(
    constraint: InstrumentConstraint,
    values: Mapping[str, Any] | Any = None,
    *,
    as_of_date: date | None = None,
    condition_evaluator: Callable[..., bool | None] | None = None,
    state_bounds_resolver: Callable[..., tuple[Decimal | None, Decimal | None] | None] | None = None,
) -> ConstraintEvaluationResult:
    """Evaluate contractual feasibility of a single constraint (Section 23.3 & 23.4).

    Never silently marks missing measurements, conditions, or state inputs as
    ``SATISFIED`` — always yields ``INDETERMINATE`` when required evidence is
    absent, and ``NOT_APPLICABLE`` when outside the effective period or when an
    applicability condition explicitly evaluates to ``False``.
    """
    if not isinstance(constraint, InstrumentConstraint):
        raise TypeError("constraint must be an InstrumentConstraint instance")
    as_of_d = _coerce_date(as_of_date, "as_of_date")
    norm = _normalise_constraint_type(constraint.constraint_type)

    # 1. Temporal applicability check (except TEMPORAL constraint where effective_period IS the test)
    if norm is not ConstraintType.TEMPORAL and constraint.effective_period is not None:
        if as_of_d is None:
            return ConstraintEvaluationResult(
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                status=ConstraintEvaluationStatus.INDETERMINATE,
                lower_bound=constraint.lower_bound,
                upper_bound=constraint.upper_bound,
                unit=constraint.unit,
                target_reference=constraint.target_reference,
                enforcement=constraint.enforcement,
                reason="Effective period defined on constraint but as_of_date was not supplied",
            )
        if not _date_in_period(as_of_d, constraint.effective_period):
            return ConstraintEvaluationResult(
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                status=ConstraintEvaluationStatus.NOT_APPLICABLE,
                lower_bound=constraint.lower_bound,
                upper_bound=constraint.upper_bound,
                unit=constraint.unit,
                target_reference=constraint.target_reference,
                as_of_date=as_of_d,
                enforcement=constraint.enforcement,
                reason=f"Date {as_of_d.isoformat()} is outside constraint effective_period",
            )

    # 2. Applicability condition check (CONDITIONAL or any constraint with condition_reference)
    if constraint.condition_reference is not None and norm is not ConstraintType.STATE_DEPENDENT:
        cond_val: bool | None = None
        if condition_evaluator is not None:
            cond_val = condition_evaluator(constraint.condition_reference, values=values, as_of_date=as_of_d)
        elif isinstance(values, Mapping) and constraint.condition_reference in values:
            raw_c = values[constraint.condition_reference]
            cond_val = raw_c if isinstance(raw_c, bool) else None
        if cond_val is False:
            return ConstraintEvaluationResult(
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                status=ConstraintEvaluationStatus.NOT_APPLICABLE,
                lower_bound=constraint.lower_bound,
                upper_bound=constraint.upper_bound,
                unit=constraint.unit,
                target_reference=constraint.target_reference,
                as_of_date=as_of_d,
                enforcement=constraint.enforcement,
                reason=f"Condition {constraint.condition_reference!r} evaluated to False",
            )
        if cond_val is None:
            return ConstraintEvaluationResult(
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                status=ConstraintEvaluationStatus.INDETERMINATE,
                lower_bound=constraint.lower_bound,
                upper_bound=constraint.upper_bound,
                unit=constraint.unit,
                target_reference=constraint.target_reference,
                as_of_date=as_of_d,
                enforcement=constraint.enforcement,
                reason=f"Condition {constraint.condition_reference!r} is unresolved",
            )

    # 3. TEMPORAL / AVAILABILITY window evaluation
    if norm is ConstraintType.TEMPORAL:
        found, obs = _lookup_observed_value(constraint, values)
        candidate = _coerce_date(obs, "observed_date") if (found and isinstance(obs, (date, str)) and not isinstance(obs, datetime)) else as_of_d
        if candidate is None or constraint.effective_period is None:
            return ConstraintEvaluationResult(
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                status=ConstraintEvaluationStatus.INDETERMINATE,
                target_reference=constraint.target_reference,
                as_of_date=as_of_d,
                enforcement=constraint.enforcement,
                reason="Missing candidate date or effective_period for temporal constraint",
            )
        ok = _date_in_period(candidate, constraint.effective_period)
        return ConstraintEvaluationResult(
            constraint_id=constraint.constraint_id,
            constraint_type=constraint.constraint_type,
            status=ConstraintEvaluationStatus.SATISFIED if ok else ConstraintEvaluationStatus.VIOLATED,
            observed_value=candidate,
            target_reference=constraint.target_reference,
            as_of_date=as_of_d,
            enforcement=constraint.enforcement,
            reason="Date within permitted window" if ok else f"Date {candidate.isoformat()} outside permitted temporal window",
        )

    # 4. Discrete allowed-values constraints (LOCATION, GRADE, CURRENCY, AVAILABILITY)
    if constraint.allowed_values or norm in _DISCRETE_SET_TYPES:
        found, obs = _lookup_observed_value(constraint, values)
        if not found:
            return ConstraintEvaluationResult(
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                status=ConstraintEvaluationStatus.INDETERMINATE,
                target_reference=constraint.target_reference,
                as_of_date=as_of_d,
                enforcement=constraint.enforcement,
                reason=f"Missing observed value for discrete constraint {constraint.constraint_id!r}",
            )
        obs_str = str(obs).strip()
        if norm is ConstraintType.CURRENCY:
            allowed = {v.upper() for v in constraint.allowed_values}
            ok = obs_str.upper() in allowed
        else:
            ok = obs_str in constraint.allowed_values
        return ConstraintEvaluationResult(
            constraint_id=constraint.constraint_id,
            constraint_type=constraint.constraint_type,
            status=ConstraintEvaluationStatus.SATISFIED if ok else ConstraintEvaluationStatus.VIOLATED,
            observed_value=obs_str,
            target_reference=constraint.target_reference,
            as_of_date=as_of_d,
            enforcement=constraint.enforcement,
            reason=f"Value {obs_str!r} is permitted" if ok else f"Value {obs_str!r} not in allowed set {sorted(constraint.allowed_values)}",
        )

    # 5. State-dependent dynamic bounds (e.g., storage injection/withdrawal rate as function of inventory)
    lo = constraint.lower_bound
    hi = constraint.upper_bound
    if norm is ConstraintType.STATE_DEPENDENT:
        resolved_bounds: tuple[Decimal | None, Decimal | None] | None = None
        if state_bounds_resolver is not None:
            resolved_bounds = state_bounds_resolver(constraint, values=values, as_of_date=as_of_d)
        else:
            state_key = str(constraint.parameters.get("state_key") or constraint.condition_reference or "")
            schedule = constraint.parameters.get("state_schedule")
            if state_key and isinstance(values, Mapping) and state_key in values and values[state_key] is not None and isinstance(schedule, (list, tuple)):
                state_num, _ = _convert_numeric_to_unit(values[state_key], None)
                if state_num is not None:
                    for band in schedule:
                        b_min = _coerce_decimal(band.get("min_state"), "min_state")
                        b_max = _coerce_decimal(band.get("max_state"), "max_state")
                        if (b_min is None or state_num >= b_min) and (b_max is None or state_num <= b_max):
                            resolved_bounds = (
                                _coerce_decimal(band.get("lower_bound"), "lower_bound"),
                                _coerce_decimal(band.get("upper_bound"), "upper_bound"),
                            )
                            break
        if resolved_bounds is None:
            return ConstraintEvaluationResult(
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                status=ConstraintEvaluationStatus.INDETERMINATE,
                unit=constraint.unit,
                target_reference=constraint.target_reference,
                as_of_date=as_of_d,
                enforcement=constraint.enforcement,
                reason=f"Missing state measurement or unresolved state bounds for {constraint.constraint_id!r}",
            )
        lo, hi = resolved_bounds

    # 6. Numeric bound evaluation (with Core Units conversion & strict INDETERMINATE on missing data)
    found, raw_obs = _lookup_observed_value(constraint, values)
    if not found:
        return ConstraintEvaluationResult(
            constraint_id=constraint.constraint_id,
            constraint_type=constraint.constraint_type,
            status=ConstraintEvaluationStatus.INDETERMINATE,
            lower_bound=lo,
            upper_bound=hi,
            unit=constraint.unit,
            target_reference=constraint.target_reference,
            as_of_date=as_of_d,
            enforcement=constraint.enforcement,
            reason=f"Missing measurement for {constraint.target_reference or constraint.constraint_id!r}",
        )

    num_val, err = _convert_numeric_to_unit(raw_obs, constraint.unit)
    if num_val is None:
        return ConstraintEvaluationResult(
            constraint_id=constraint.constraint_id,
            constraint_type=constraint.constraint_type,
            status=ConstraintEvaluationStatus.INDETERMINATE,
            observed_value=raw_obs,
            lower_bound=lo,
            upper_bound=hi,
            unit=constraint.unit,
            target_reference=constraint.target_reference,
            as_of_date=as_of_d,
            enforcement=constraint.enforcement,
            reason=f"Could not evaluate observed value: {err}",
        )

    if lo is not None:
        below = (num_val < lo) if constraint.inclusive_lower else (num_val <= lo)
        if below:
            return ConstraintEvaluationResult(
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                status=ConstraintEvaluationStatus.VIOLATED,
                observed_value=num_val,
                lower_bound=lo,
                upper_bound=hi,
                unit=constraint.unit,
                target_reference=constraint.target_reference,
                as_of_date=as_of_d,
                breach_amount=lo - num_val,
                enforcement=constraint.enforcement,
                reason=f"Observed {num_val} breaches lower bound {lo}",
            )

    if hi is not None:
        above = (num_val > hi) if constraint.inclusive_upper else (num_val >= hi)
        if above:
            return ConstraintEvaluationResult(
                constraint_id=constraint.constraint_id,
                constraint_type=constraint.constraint_type,
                status=ConstraintEvaluationStatus.VIOLATED,
                observed_value=num_val,
                lower_bound=lo,
                upper_bound=hi,
                unit=constraint.unit,
                target_reference=constraint.target_reference,
                as_of_date=as_of_d,
                breach_amount=num_val - hi,
                enforcement=constraint.enforcement,
                reason=f"Observed {num_val} breaches upper bound {hi}",
            )

    return ConstraintEvaluationResult(
        constraint_id=constraint.constraint_id,
        constraint_type=constraint.constraint_type,
        status=ConstraintEvaluationStatus.SATISFIED,
        observed_value=num_val,
        lower_bound=lo,
        upper_bound=hi,
        unit=constraint.unit,
        target_reference=constraint.target_reference,
        as_of_date=as_of_d,
        enforcement=constraint.enforcement,
        reason="Constraint satisfied",
    )


def evaluate_constraints(
    constraints: Iterable[InstrumentConstraint] | BaseInstrument | InstrumentContract,
    values: Mapping[str, Any] | None = None,
    *,
    as_of_date: date | None = None,
    condition_evaluator: Callable[..., bool | None] | None = None,
    state_bounds_resolver: Callable[..., tuple[Decimal | None, Decimal | None] | None] | None = None,
    active_only: bool = False,
) -> ConstraintBatchEvaluation:
    """Evaluate a collection of constraints (or all constraints on an instrument/contract)."""
    items = _extract_constraints(constraints)
    if active_only:
        if as_of_date is None:
            raise ValueError("active_only=True requires explicit as_of_date")
        items = get_active_constraints(
            items,
            as_of_date=as_of_date,
            condition_evaluator=condition_evaluator,
            values=values,
        )

    results = tuple(
        evaluate_constraint(
            c,
            values,
            as_of_date=as_of_date,
            condition_evaluator=condition_evaluator,
            state_bounds_resolver=state_bounds_resolver,
        )
        for c in items
    )

    statuses = {r.status for r in results}
    if ConstraintEvaluationStatus.VIOLATED in statuses:
        overall = ConstraintEvaluationStatus.VIOLATED
    elif ConstraintEvaluationStatus.INDETERMINATE in statuses:
        overall = ConstraintEvaluationStatus.INDETERMINATE
    elif ConstraintEvaluationStatus.SATISFIED in statuses:
        overall = ConstraintEvaluationStatus.SATISFIED
    else:
        overall = ConstraintEvaluationStatus.NOT_APPLICABLE

    hard_blocking = any(
        r.enforcement == "hard"
        and r.status in {ConstraintEvaluationStatus.VIOLATED, ConstraintEvaluationStatus.INDETERMINATE}
        for r in results
    )
    return ConstraintBatchEvaluation(
        results=results,
        overall_status=overall,
        is_feasible=not hard_blocking,
    )


def get_active_constraints(
    target: Iterable[InstrumentConstraint] | BaseInstrument | InstrumentContract,
    *,
    as_of_date: date,
    condition_evaluator: Callable[..., bool | None] | None = None,
    values: Mapping[str, Any] | None = None,
) -> tuple[InstrumentConstraint, ...]:
    """Return constraints active on an explicit ``as_of_date`` (never calls system clock)."""
    d = _coerce_date(as_of_date, "as_of_date")
    if d is None:
        raise ValueError("as_of_date is required for get_active_constraints")

    active: list[InstrumentConstraint] = []
    for c in _extract_constraints(target):
        if c.effective_period is not None and not _date_in_period(d, c.effective_period):
            continue
        if c.condition_reference is not None and _normalise_constraint_type(c.constraint_type) is not ConstraintType.STATE_DEPENDENT:
            cond_val: bool | None = None
            if condition_evaluator is not None:
                cond_val = condition_evaluator(c.condition_reference, values=values, as_of_date=d)
            elif isinstance(values, Mapping) and c.condition_reference in values:
                raw_c = values[c.condition_reference]
                cond_val = raw_c if isinstance(raw_c, bool) else None
            if cond_val is False:
                continue
        active.append(c)
    return tuple(active)


def combine_constraints(
    *constraint_groups: Iterable[InstrumentConstraint] | InstrumentConstraint,
) -> tuple[InstrumentConstraint, ...]:
    """Combine multiple constraints or constraint groups deterministically without silent mutation."""
    seen: dict[str, InstrumentConstraint] = {}
    order: list[str] = []
    for group in constraint_groups:
        items = (group,) if isinstance(group, InstrumentConstraint) else tuple(group)
        for c in items:
            if not isinstance(c, InstrumentConstraint):
                raise TypeError("combine_constraints expects InstrumentConstraint instances")
            if c.constraint_id not in seen:
                seen[c.constraint_id] = c
                order.append(c.constraint_id)
            elif seen[c.constraint_id] != c:
                seen[c.constraint_id] = intersect_constraints(
                    seen[c.constraint_id],
                    c,
                    constraint_id=c.constraint_id,
                )
    return tuple(seen[k] for k in order)


def intersect_constraints(
    a: InstrumentConstraint,
    b: InstrumentConstraint,
    *,
    constraint_id: str | None = None,
) -> InstrumentConstraint:
    """Intersect two compatible constraints into a single tighter constraint (raises ValueError if infeasible)."""
    if not isinstance(a, InstrumentConstraint) or not isinstance(b, InstrumentConstraint):
        raise TypeError("intersect_constraints requires two InstrumentConstraint instances")

    if a.target_reference is not None and b.target_reference is not None and a.target_reference != b.target_reference:
        raise ValueError(
            f"Cannot intersect constraints targeting different references: "
            f"{a.target_reference!r} vs {b.target_reference!r}"
        )

    # Unit compatibility & conversion to target unit (a.unit preferred)
    target_unit = a.unit or b.unit
    b_lo = b.lower_bound
    b_hi = b.upper_bound
    if a.unit is not None and b.unit is not None and a.unit.lower() != b.unit.lower():
        dim_a = _classify_unit_dimension(a.unit)
        dim_b = _classify_unit_dimension(b.unit)
        if dim_a is None or dim_b is None or dim_a != dim_b:
            raise ValueError(
                f"Cannot intersect constraints with incompatible unit dimensions: {a.unit!r} ({dim_a}) vs {b.unit!r} ({dim_b})"
            )
        if b_lo is not None:
            b_lo = _convert_bound_between_units(b_lo, b.unit, a.unit)
        if b_hi is not None:
            b_hi = _convert_bound_between_units(b_hi, b.unit, a.unit)

    # Numeric bound intersection
    lo_candidates = [x for x in (a.lower_bound, b_lo) if x is not None]
    hi_candidates = [x for x in (a.upper_bound, b_hi) if x is not None]
    new_lo = max(lo_candidates) if lo_candidates else None
    new_hi = min(hi_candidates) if hi_candidates else None
    if new_lo is not None and new_hi is not None and new_lo > new_hi:
        raise ValueError(
            f"Incompatible constraints {a.constraint_id!r} and {b.constraint_id!r}: "
            f"intersected lower_bound ({new_lo}) > upper_bound ({new_hi})"
        )

    # Inclusive boundary tightening when bounds coincide
    inc_lo = a.inclusive_lower if (new_lo == a.lower_bound and new_lo != b_lo) else (
        b.inclusive_lower if (new_lo == b_lo and new_lo != a.lower_bound) else (a.inclusive_lower and b.inclusive_lower)
    )
    inc_hi = a.inclusive_upper if (new_hi == a.upper_bound and new_hi != b_hi) else (
        b.inclusive_upper if (new_hi == b_hi and new_hi != a.upper_bound) else (a.inclusive_upper and b.inclusive_upper)
    )
    if new_lo is not None and new_hi is not None and new_lo == new_hi and not (inc_lo and inc_hi):
        raise ValueError(
            f"Incompatible strict bounds for {a.constraint_id!r} and {b.constraint_id!r} at boundary {new_lo}"
        )

    # Discrete allowed_values intersection
    if a.allowed_values and b.allowed_values:
        new_allowed = a.allowed_values & b.allowed_values
        if not new_allowed:
            raise ValueError(
                f"Incompatible allowed_values between {a.constraint_id!r} ({sorted(a.allowed_values)}) "
                f"and {b.constraint_id!r} ({sorted(b.allowed_values)})"
            )
    else:
        new_allowed = a.allowed_values or b.allowed_values

    # Effective period intersection
    new_period = a.effective_period or b.effective_period
    if a.effective_period is not None and b.effective_period is not None:
        if not _periods_overlap(a.effective_period, b.effective_period):
            raise ValueError(
                f"Disjoint effective periods between {a.constraint_id!r} and {b.constraint_id!r}"
            )
        s1, e1, ex1 = _extract_period_bounds(a.effective_period)
        s2, e2, ex2 = _extract_period_bounds(b.effective_period)
        from datetime import timedelta

        starts = [s for s in (s1, s2) if s is not None]
        ends_ex = [
            e if ex else (e + timedelta(days=1))
            for e, ex in ((e1, ex1), (e2, ex2))
            if e is not None
        ]
        new_start = max(starts) if starts else None
        new_end = min(ends_ex) if ends_ex else None
        if new_start is not None and new_end is not None:
            new_period = DateRange(new_start, new_end)

    return InstrumentConstraint(
        constraint_id=constraint_id or f"INTERSECT:{a.constraint_id}:{b.constraint_id}",
        constraint_type=a.constraint_type,
        scope=a.scope,
        target_reference=a.target_reference or b.target_reference,
        lower_bound=new_lo,
        upper_bound=new_hi,
        unit=target_unit,
        currency=a.currency or b.currency,
        effective_period=new_period,
        condition_reference=a.condition_reference or b.condition_reference,
        allowed_values=new_allowed,
        inclusive_lower=inc_lo,
        inclusive_upper=inc_hi,
        enforcement="hard" if ("hard" in (a.enforcement, b.enforcement)) else a.enforcement,
        description=f"Intersection of {a.constraint_id} and {b.constraint_id}",
    )


def detect_incompatible_constraints(
    constraints: Iterable[InstrumentConstraint] | BaseInstrument | InstrumentContract,
) -> tuple[InstrumentValidationIssue, ...]:
    """Detect conflicting numeric bounds, disjoint allowed sets, or unit incompatibilities on shared targets."""
    items = _extract_constraints(constraints)
    issues: list[InstrumentValidationIssue] = []

    # Group by comparable target key (explicit target_reference, else normalised family)
    def _group_key(c: InstrumentConstraint) -> str:
        if c.target_reference is not None:
            return f"target:{c.target_reference}"
        norm = _normalise_constraint_type(c.constraint_type)
        if norm in {ConstraintType.MINIMUM_QUANTITY, ConstraintType.MAXIMUM_QUANTITY}:
            return "family:quantity"
        return f"type:{norm.value if norm is not None else c.constraint_type}"

    groups: dict[str, list[InstrumentConstraint]] = {}
    for c in items:
        groups.setdefault(_group_key(c), []).append(c)

    for gkey, group in sorted(groups.items()):
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if not _periods_overlap(a.effective_period, b.effective_period):
                    continue
                try:
                    intersect_constraints(a, b)
                except ValueError as exc:
                    issues.append(
                        InstrumentValidationIssue(
                            code="INCOMPATIBLE_CONSTRAINTS",
                            message=f"[{gkey}] {exc}",
                            severity=ValidationSeverity.ERROR,
                            field_path=f"constraints.{a.constraint_id}",
                        )
                    )
    return tuple(issues)


def get_constraint_violations(
    constraints_or_batch: ConstraintBatchEvaluation | Iterable[InstrumentConstraint] | BaseInstrument | InstrumentContract,
    values: Mapping[str, Any] | None = None,
    *,
    as_of_date: date | None = None,
    condition_evaluator: Callable[..., bool | None] | None = None,
    state_bounds_resolver: Callable[..., tuple[Decimal | None, Decimal | None] | None] | None = None,
) -> tuple[ConstraintEvaluationResult, ...]:
    """Return all ``VIOLATED`` constraint evaluation results."""
    if isinstance(constraints_or_batch, ConstraintBatchEvaluation):
        return constraints_or_batch.violations
    batch = evaluate_constraints(
        constraints_or_batch,
        values,
        as_of_date=as_of_date,
        condition_evaluator=condition_evaluator,
        state_bounds_resolver=state_bounds_resolver,
    )
    return batch.violations
