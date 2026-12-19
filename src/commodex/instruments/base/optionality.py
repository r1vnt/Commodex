"""Financial, physical, operational, and commercial optionality for Commodex instruments (Section 22).

Models contractual rights and elections across all 14 commodity optionality
categories — financial exercise, quantity/swing, timing, location, grade,
destination (LNG cargo diversion), settlement election, maturity extension,
cancellation/callability, storage injection/withdrawal, infrastructure capacity,
substitution, make-up rights, and multiple-exercise rights.

Strictly declarative: optimal exercise policies and real-option valuation remain
downstream Pricing / Risk responsibilities.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

from ..specifications.contractual.quantity_optionality import QuantityOptionalitySpecification
from ..lifecycle.exercise.eligibility import check_exercise_eligibility
from ..specifications.identifiers import _text
from .base import BaseInstrument, CompositeInstrument
from .context import _coerce_date, _opt_text
from .contract import InstrumentContract
from .enums import InstrumentCapability, InstrumentType, ValidationSeverity
from .types import (
    InstrumentConstraint,
    InstrumentOptionality,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    PartyReference,
)

__all__ = (
    "check_exercise_eligibility",
    "QuantityOptionalitySpecification",
    # Section 22.1 & 22.2 — Enums & Models
    "OptionalityType",
    "OptionalityAction",
    "InstrumentOptionality",
    "ExerciseRequirement",
    "FINANCIAL_OPTIONALITY_TYPES",
    "QUANTITY_OPTIONALITY_TYPES",
    "DELIVERY_OPTIONALITY_TYPES",
    # Section 22.3 — All 9 required public functions
    "get_optionality",
    "get_optionality_types",
    "get_eligible_actions",
    "get_exercise_requirements",
    "get_optionality_constraints",
    "has_financial_optionality",
    "has_quantity_optionality",
    "has_delivery_optionality",
    "validate_optionality",
)


# ---------------------------------------------------------------------------
# Section 22.1 — Optionality Types (14 Types) & Canonical Actions
# ---------------------------------------------------------------------------


class OptionalityType(StrEnum):
    """All 14 contractual optionality categories across financial and physical commodities (Section 22.1)."""

    FINANCIAL_EXERCISE = "financial_exercise"
    QUANTITY_OPTIONALITY = "quantity_optionality"
    TIMING_OPTIONALITY = "timing_optionality"
    LOCATION_OPTIONALITY = "location_optionality"
    GRADE_OPTIONALITY = "grade_optionality"
    DESTINATION_OPTIONALITY = "destination_optionality"
    SETTLEMENT_OPTIONALITY = "settlement_optionality"
    EXTENSION_OPTIONALITY = "extension_optionality"
    CANCELLATION_OPTIONALITY = "cancellation_optionality"
    STORAGE_OPTIONALITY = "storage_optionality"
    CAPACITY_OPTIONALITY = "capacity_optionality"
    SUBSTITUTION_OPTIONALITY = "substitution_optionality"
    MAKE_UP_RIGHTS = "make_up_rights"
    MULTIPLE_EXERCISE_RIGHTS = "multiple_exercise_rights"


class OptionalityAction(StrEnum):
    """Canonical contractual actions available to an optionality holder."""

    EXERCISE = "exercise"
    ABANDON = "abandon"
    PARTIAL_EXERCISE = "partial_exercise"
    SWING_UP = "swing_up"
    SWING_DOWN = "swing_down"
    NOMINATE = "nominate"
    RENOMINATE = "renominate"
    SELECT_DELIVERY_WINDOW = "select_delivery_window"
    SELECT_LOCATION = "select_location"
    SELECT_GRADE = "select_grade"
    DIVERT_DESTINATION = "divert_destination"
    ELECT_CASH_SETTLEMENT = "elect_cash_settlement"
    ELECT_PHYSICAL_SETTLEMENT = "elect_physical_settlement"
    EXTEND_MATURITY = "extend_maturity"
    CANCEL = "cancel"
    INJECT = "inject"
    WITHDRAW = "withdraw"
    UTILISE_CAPACITY = "utilise_capacity"
    SUBSTITUTE = "substitute"
    CLAIM_MAKE_UP = "claim_make_up"
    CARRY_FORWARD = "carry_forward"


_TYPE_ALIASES: dict[str, OptionalityType] = {
    "financial": OptionalityType.FINANCIAL_EXERCISE,
    "exercise": OptionalityType.FINANCIAL_EXERCISE,
    "option_exercise": OptionalityType.FINANCIAL_EXERCISE,
    "quantity": OptionalityType.QUANTITY_OPTIONALITY,
    "swing": OptionalityType.QUANTITY_OPTIONALITY,
    "timing": OptionalityType.TIMING_OPTIONALITY,
    "delivery_window": OptionalityType.TIMING_OPTIONALITY,
    "location": OptionalityType.LOCATION_OPTIONALITY,
    "grade": OptionalityType.GRADE_OPTIONALITY,
    "quality": OptionalityType.GRADE_OPTIONALITY,
    "destination": OptionalityType.DESTINATION_OPTIONALITY,
    "diversion": OptionalityType.DESTINATION_OPTIONALITY,
    "settlement": OptionalityType.SETTLEMENT_OPTIONALITY,
    "settlement_election": OptionalityType.SETTLEMENT_OPTIONALITY,
    "extension": OptionalityType.EXTENSION_OPTIONALITY,
    "renewal": OptionalityType.EXTENSION_OPTIONALITY,
    "cancellation": OptionalityType.CANCELLATION_OPTIONALITY,
    "callable": OptionalityType.CANCELLATION_OPTIONALITY,
    "early_termination": OptionalityType.CANCELLATION_OPTIONALITY,
    "storage": OptionalityType.STORAGE_OPTIONALITY,
    "capacity": OptionalityType.CAPACITY_OPTIONALITY,
    "substitution": OptionalityType.SUBSTITUTION_OPTIONALITY,
    "make_up": OptionalityType.MAKE_UP_RIGHTS,
    "multiple_exercise": OptionalityType.MULTIPLE_EXERCISE_RIGHTS,
}

FINANCIAL_OPTIONALITY_TYPES: frozenset[OptionalityType] = frozenset(
    {
        OptionalityType.FINANCIAL_EXERCISE,
        OptionalityType.SETTLEMENT_OPTIONALITY,
        OptionalityType.EXTENSION_OPTIONALITY,
        OptionalityType.CANCELLATION_OPTIONALITY,
    }
)

QUANTITY_OPTIONALITY_TYPES: frozenset[OptionalityType] = frozenset(
    {
        OptionalityType.QUANTITY_OPTIONALITY,
        OptionalityType.MAKE_UP_RIGHTS,
        OptionalityType.STORAGE_OPTIONALITY,
        OptionalityType.CAPACITY_OPTIONALITY,
        OptionalityType.MULTIPLE_EXERCISE_RIGHTS,
    }
)

DELIVERY_OPTIONALITY_TYPES: frozenset[OptionalityType] = frozenset(
    {
        OptionalityType.TIMING_OPTIONALITY,
        OptionalityType.LOCATION_OPTIONALITY,
        OptionalityType.GRADE_OPTIONALITY,
        OptionalityType.DESTINATION_OPTIONALITY,
        OptionalityType.SUBSTITUTION_OPTIONALITY,
        OptionalityType.STORAGE_OPTIONALITY,
        OptionalityType.CAPACITY_OPTIONALITY,
    }
)

_DEFAULT_ACTIONS_BY_TYPE: dict[OptionalityType, tuple[str, ...]] = {
    OptionalityType.FINANCIAL_EXERCISE: (OptionalityAction.EXERCISE.value, OptionalityAction.ABANDON.value),
    OptionalityType.QUANTITY_OPTIONALITY: (
        OptionalityAction.SWING_UP.value,
        OptionalityAction.SWING_DOWN.value,
        OptionalityAction.NOMINATE.value,
    ),
    OptionalityType.TIMING_OPTIONALITY: (OptionalityAction.SELECT_DELIVERY_WINDOW.value,),
    OptionalityType.LOCATION_OPTIONALITY: (OptionalityAction.SELECT_LOCATION.value,),
    OptionalityType.GRADE_OPTIONALITY: (OptionalityAction.SELECT_GRADE.value,),
    OptionalityType.DESTINATION_OPTIONALITY: (OptionalityAction.DIVERT_DESTINATION.value,),
    OptionalityType.SETTLEMENT_OPTIONALITY: (
        OptionalityAction.ELECT_CASH_SETTLEMENT.value,
        OptionalityAction.ELECT_PHYSICAL_SETTLEMENT.value,
    ),
    OptionalityType.EXTENSION_OPTIONALITY: (OptionalityAction.EXTEND_MATURITY.value,),
    OptionalityType.CANCELLATION_OPTIONALITY: (OptionalityAction.CANCEL.value,),
    OptionalityType.STORAGE_OPTIONALITY: (OptionalityAction.INJECT.value, OptionalityAction.WITHDRAW.value),
    OptionalityType.CAPACITY_OPTIONALITY: (OptionalityAction.UTILISE_CAPACITY.value, OptionalityAction.NOMINATE.value),
    OptionalityType.SUBSTITUTION_OPTIONALITY: (OptionalityAction.SUBSTITUTE.value,),
    OptionalityType.MAKE_UP_RIGHTS: (OptionalityAction.CLAIM_MAKE_UP.value, OptionalityAction.CARRY_FORWARD.value),
    OptionalityType.MULTIPLE_EXERCISE_RIGHTS: (
        OptionalityAction.EXERCISE.value,
        OptionalityAction.PARTIAL_EXERCISE.value,
        OptionalityAction.ABANDON.value,
    ),
}


def _normalise_optionality_type(raw: OptionalityType | str) -> OptionalityType | None:
    if isinstance(raw, OptionalityType):
        return raw
    key = _text(str(raw), "optionality_type").lower()
    if key in _TYPE_ALIASES:
        return _TYPE_ALIASES[key]
    try:
        return OptionalityType(key)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseRequirement:
    """Declarative contractual exercise/election requirement (no optimal-exercise valuation)."""

    optionality_id: str
    optionality_type: OptionalityType
    holder_reference: PartyReference | None = None
    exercise_style: str | None = None
    exercise_rule_reference: str | None = None
    notice_period_days: int | None = None
    window_start: date | None = None
    window_end: date | None = None
    eligible_actions: tuple[str, ...] = ()
    allow_partial: bool = False
    allow_multiple: bool = False
    outcome_reference: str | None = None
    constraints: tuple[InstrumentConstraint, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "optionality_id", _text(self.optionality_id, "optionality_id"))
        ot = _normalise_optionality_type(self.optionality_type)
        if ot is None:
            raise ValueError(f"Unknown OptionalityType: {self.optionality_type!r}")
        object.__setattr__(self, "optionality_type", ot)
        if self.holder_reference is not None and not isinstance(self.holder_reference, PartyReference):
            raise TypeError("holder_reference must be a PartyReference or None")
        object.__setattr__(self, "exercise_style", _opt_text(self.exercise_style, "exercise_style"))
        object.__setattr__(self, "exercise_rule_reference", _opt_text(self.exercise_rule_reference, "exercise_rule_reference"))
        object.__setattr__(self, "window_start", _coerce_date(self.window_start, "window_start"))
        object.__setattr__(self, "window_end", _coerce_date(self.window_end, "window_end"))
        object.__setattr__(self, "eligible_actions", tuple(self.eligible_actions))
        if not isinstance(self.allow_partial, bool):
            raise TypeError("allow_partial must be a bool")
        if not isinstance(self.allow_multiple, bool):
            raise TypeError("allow_multiple must be a bool")
        object.__setattr__(self, "outcome_reference", _opt_text(self.outcome_reference, "outcome_reference"))
        object.__setattr__(self, "constraints", tuple(self.constraints))

    def to_dict(self) -> dict[str, Any]:
        return {
            "optionality_id": self.optionality_id,
            "optionality_type": self.optionality_type.value,
            "holder_reference": self.holder_reference.to_dict() if self.holder_reference is not None else None,
            "exercise_style": self.exercise_style,
            "exercise_rule_reference": self.exercise_rule_reference,
            "notice_period_days": self.notice_period_days,
            "window_start": self.window_start.isoformat() if self.window_start is not None else None,
            "window_end": self.window_end.isoformat() if self.window_end is not None else None,
            "eligible_actions": list(self.eligible_actions),
            "allow_partial": self.allow_partial,
            "allow_multiple": self.allow_multiple,
            "outcome_reference": self.outcome_reference,
            "constraints": [c.to_dict() for c in self.constraints],
        }


# ---------------------------------------------------------------------------
# Section 22.3 — All 9 Required Public Functions
# ---------------------------------------------------------------------------


def _dedupe_optionalities(items: Iterable[InstrumentOptionality]) -> tuple[InstrumentOptionality, ...]:
    seen: set[str] = set()
    ordered: list[InstrumentOptionality] = []
    for item in items:
        key = item.optionality_id or item.optionality_type
        if key not in seen:
            seen.add(key)
            ordered.append(item)
    return tuple(ordered)


def get_optionality(
    target: BaseInstrument | InstrumentContract | InstrumentOptionality,
) -> tuple[InstrumentOptionality, ...]:
    """Return all declared and structurally implied :class:`InstrumentOptionality` records (Section 22.3)."""
    if isinstance(target, InstrumentOptionality):
        return (target,)

    if isinstance(target, InstrumentContract):
        out: list[InstrumentOptionality] = []
        if target.instrument is not None:
            out.extend(get_optionality(target.instrument))
        out.extend(target.terms.optionalities)
        return _dedupe_optionalities(out)

    if not isinstance(target, BaseInstrument):
        raise TypeError(f"Unsupported target for get_optionality: {type(target).__name__}")

    out = list(target.terms.optionalities)

    # Structured OptionalityTerms on InstrumentTerms.optionality
    opt_terms = getattr(target.terms, "optionality", None)
    if opt_terms is not None:
        if isinstance(opt_terms, InstrumentOptionality):
            out.append(opt_terms)
        elif hasattr(opt_terms, "optionality_types"):
            for ot in getattr(opt_terms, "optionality_types", ()):
                norm = _normalise_optionality_type(ot)
                if norm is not None:
                    out.append(
                        InstrumentOptionality(
                            optionality_id=f"{target.instrument_id}:{norm.value}",
                            optionality_type=norm.value,
                            exercise_style=getattr(opt_terms, "exercise_style", None),
                            notice_period_days=getattr(opt_terms, "notice_period_days", None),
                            eligible_actions=_DEFAULT_ACTIONS_BY_TYPE.get(norm, ()),
                        )
                    )

    # Nested CompositeInstrument components
    if isinstance(target, CompositeInstrument):
        for comp in target.components:
            out.extend(get_optionality(comp))

    # Derive structurally implied optionality when not explicitly listed
    present_types = {_normalise_optionality_type(o.optionality_type) for o in out}
    caps = target.capabilities
    itype = target.instrument_type
    prefix = str(target.instrument_id)

    if (itype is InstrumentType.OPTION or InstrumentCapability.EXERCISABLE in caps) and OptionalityType.FINANCIAL_EXERCISE not in present_types:
        actions = list(_DEFAULT_ACTIONS_BY_TYPE[OptionalityType.FINANCIAL_EXERCISE])
        if InstrumentCapability.PARTIALLY_EXERCISABLE in caps and OptionalityAction.PARTIAL_EXERCISE.value not in actions:
            actions.append(OptionalityAction.PARTIAL_EXERCISE.value)
        out.append(
            InstrumentOptionality(
                optionality_id=f"{prefix}:FINANCIAL_EXERCISE",
                optionality_type=OptionalityType.FINANCIAL_EXERCISE.value,
                eligible_actions=tuple(actions),
            )
        )
    if itype is InstrumentType.STORAGE and OptionalityType.STORAGE_OPTIONALITY not in present_types:
        out.append(
            InstrumentOptionality(
                optionality_id=f"{prefix}:STORAGE_OPTIONALITY",
                optionality_type=OptionalityType.STORAGE_OPTIONALITY.value,
                eligible_actions=_DEFAULT_ACTIONS_BY_TYPE[OptionalityType.STORAGE_OPTIONALITY],
            )
        )
    if itype in {InstrumentType.CAPACITY, InstrumentType.TRANSPORTATION} and OptionalityType.CAPACITY_OPTIONALITY not in present_types:
        out.append(
            InstrumentOptionality(
                optionality_id=f"{prefix}:CAPACITY_OPTIONALITY",
                optionality_type=OptionalityType.CAPACITY_OPTIONALITY.value,
                eligible_actions=_DEFAULT_ACTIONS_BY_TYPE[OptionalityType.CAPACITY_OPTIONALITY],
            )
        )
    if InstrumentCapability.CALLABLE in caps and OptionalityType.CANCELLATION_OPTIONALITY not in present_types:
        out.append(
            InstrumentOptionality(
                optionality_id=f"{prefix}:CANCELLATION_OPTIONALITY",
                optionality_type=OptionalityType.CANCELLATION_OPTIONALITY.value,
                eligible_actions=_DEFAULT_ACTIONS_BY_TYPE[OptionalityType.CANCELLATION_OPTIONALITY],
            )
        )
    if InstrumentCapability.EXTENDIBLE in caps and OptionalityType.EXTENSION_OPTIONALITY not in present_types:
        out.append(
            InstrumentOptionality(
                optionality_id=f"{prefix}:EXTENSION_OPTIONALITY",
                optionality_type=OptionalityType.EXTENSION_OPTIONALITY.value,
                eligible_actions=_DEFAULT_ACTIONS_BY_TYPE[OptionalityType.EXTENSION_OPTIONALITY],
            )
        )
    sd = target.terms.settlement_definition
    if sd is not None and sd.settlement_method == "optional" and OptionalityType.SETTLEMENT_OPTIONALITY not in present_types:
        out.append(
            InstrumentOptionality(
                optionality_id=f"{prefix}:SETTLEMENT_OPTIONALITY",
                optionality_type=OptionalityType.SETTLEMENT_OPTIONALITY.value,
                settlement_options=("cash", "physical"),
                eligible_actions=_DEFAULT_ACTIONS_BY_TYPE[OptionalityType.SETTLEMENT_OPTIONALITY],
            )
        )

    return _dedupe_optionalities(out)


def get_optionality_types(
    target: BaseInstrument | InstrumentContract | InstrumentOptionality,
) -> tuple[OptionalityType, ...]:
    """Return all distinct canonical :class:`OptionalityType` categories present on the target."""
    seen: list[OptionalityType] = []
    for opt in get_optionality(target):
        norm = _normalise_optionality_type(opt.optionality_type)
        if norm is not None and norm not in seen:
            seen.append(norm)
    return tuple(seen)


def get_eligible_actions(
    target: BaseInstrument | InstrumentContract | InstrumentOptionality,
    *,
    optionality_type: OptionalityType | str | None = None,
) -> tuple[str, ...]:
    """Return all eligible contractual actions, optionally filtered by optionality type."""
    filter_type = _normalise_optionality_type(optionality_type) if optionality_type is not None else None
    actions: list[str] = []
    for opt in get_optionality(target):
        norm = _normalise_optionality_type(opt.optionality_type)
        if filter_type is not None and norm is not filter_type:
            continue
        opt_actions = opt.eligible_actions
        if not opt_actions and norm is not None:
            opt_actions = _DEFAULT_ACTIONS_BY_TYPE.get(norm, ())
        for act in opt_actions:
            if act not in actions:
                actions.append(act)
    return tuple(actions)


def get_exercise_requirements(
    target: BaseInstrument | InstrumentContract | InstrumentOptionality,
) -> tuple[ExerciseRequirement, ...]:
    """Return declarative :class:`ExerciseRequirement` records for all optionalities on the target."""
    caps = target.capabilities if isinstance(target, BaseInstrument) else (
        target.instrument.capabilities if (isinstance(target, InstrumentContract) and target.instrument is not None) else frozenset()
    )
    reqs: list[ExerciseRequirement] = []
    for opt in get_optionality(target):
        norm = _normalise_optionality_type(opt.optionality_type)
        if norm is None:
            continue
        actions = opt.eligible_actions or _DEFAULT_ACTIONS_BY_TYPE.get(norm, ())
        allow_partial = (
            InstrumentCapability.PARTIALLY_EXERCISABLE in caps
            or OptionalityAction.PARTIAL_EXERCISE.value in actions
            or bool(opt.parameters.get("allow_partial", False))
        )
        allow_multiple = (
            norm in {
                OptionalityType.MULTIPLE_EXERCISE_RIGHTS,
                OptionalityType.QUANTITY_OPTIONALITY,
                OptionalityType.STORAGE_OPTIONALITY,
                OptionalityType.CAPACITY_OPTIONALITY,
                OptionalityType.MAKE_UP_RIGHTS,
            }
            or bool(opt.parameters.get("allow_multiple", False))
        )
        reqs.append(
            ExerciseRequirement(
                optionality_id=opt.optionality_id or f"OPT:{norm.value}",
                optionality_type=norm,
                holder_reference=opt.holder_reference,
                exercise_style=opt.exercise_style,
                exercise_rule_reference=opt.exercise_rule_reference,
                notice_period_days=opt.notice_period_days,
                window_start=opt.window_start,
                window_end=opt.window_end,
                eligible_actions=actions,
                allow_partial=allow_partial,
                allow_multiple=allow_multiple,
                outcome_reference=opt.outcome_reference,
                constraints=opt.constraints,
            )
        )
    return tuple(reqs)


def get_optionality_constraints(
    target: BaseInstrument | InstrumentContract | InstrumentOptionality,
    *,
    optionality_type: OptionalityType | str | None = None,
) -> tuple[InstrumentConstraint, ...]:
    """Return all :class:`InstrumentConstraint` records governing the target's optionalities."""
    filter_type = _normalise_optionality_type(optionality_type) if optionality_type is not None else None
    seen: set[str] = set()
    out: list[InstrumentConstraint] = []

    for opt in get_optionality(target):
        norm = _normalise_optionality_type(opt.optionality_type)
        if filter_type is not None and norm is not filter_type:
            continue
        for c in opt.constraints:
            if c.constraint_id not in seen:
                seen.add(c.constraint_id)
                out.append(c)

    # Also collect optionality-scoped constraints from InstrumentTerms.constraints
    terms = None
    if isinstance(target, BaseInstrument):
        terms = target.terms
    elif isinstance(target, InstrumentContract):
        terms = target.terms
    if terms is not None:
        for c in getattr(terms, "constraints", ()):
            if c.scope in {"optionality", "exercise", "swing", "storage", "capacity", "make_up"}:
                if filter_type is None or c.scope in filter_type.value or c.constraint_type in filter_type.value:
                    if c.constraint_id not in seen:
                        seen.add(c.constraint_id)
                        out.append(c)
    return tuple(out)


def has_financial_optionality(
    target: BaseInstrument | InstrumentContract | InstrumentOptionality,
) -> bool:
    """Return ``True`` if the instrument/contract carries financial exercise or election optionality."""
    types = set(get_optionality_types(target))
    if types & FINANCIAL_OPTIONALITY_TYPES:
        return True
    if OptionalityType.MULTIPLE_EXERCISE_RIGHTS in types:
        for opt in get_optionality(target):
            if _normalise_optionality_type(opt.optionality_type) is OptionalityType.MULTIPLE_EXERCISE_RIGHTS:
                if opt.parameters.get("domain") == "financial" or opt.exercise_style is not None:
                    return True
    return False


def has_quantity_optionality(
    target: BaseInstrument | InstrumentContract | InstrumentOptionality,
) -> bool:
    """Return ``True`` if the instrument/contract carries swing, make-up, storage, or volumetric optionality."""
    return bool(set(get_optionality_types(target)) & QUANTITY_OPTIONALITY_TYPES)


def has_delivery_optionality(
    target: BaseInstrument | InstrumentContract | InstrumentOptionality,
) -> bool:
    """Return ``True`` if the instrument/contract carries delivery timing, location, grade, destination, or operational optionality."""
    return bool(set(get_optionality_types(target)) & DELIVERY_OPTIONALITY_TYPES)


def validate_optionality(
    target: BaseInstrument | InstrumentContract | InstrumentOptionality,
) -> InstrumentValidationResult:
    """Validate structural completeness and internal consistency of optionality declarations."""
    issues: list[InstrumentValidationIssue] = []

    raw_list: tuple[InstrumentOptionality, ...]
    if isinstance(target, InstrumentOptionality):
        raw_list = (target,)
    elif isinstance(target, InstrumentContract):
        raw_list = target.terms.optionalities + (
            get_optionality(target.instrument) if target.instrument is not None else ()
        )
    elif isinstance(target, BaseInstrument):
        raw_list = target.terms.optionalities if target.terms.optionalities else get_optionality(target)
    else:
        raise TypeError(f"Unsupported target for validate_optionality: {type(target).__name__}")

    seen_ids: set[str] = set()
    for opt in raw_list:
        oid = opt.optionality_id or opt.optionality_type
        if oid in seen_ids:
            issues.append(
                InstrumentValidationIssue(
                    code="DUPLICATE_OPTIONALITY_ID",
                    message=f"Duplicate optionality_id {oid!r}",
                    severity=ValidationSeverity.ERROR,
                    field_path=f"optionality.{oid}",
                )
            )
        seen_ids.add(oid)

        norm = _normalise_optionality_type(opt.optionality_type)
        if norm is None:
            issues.append(
                InstrumentValidationIssue(
                    code="UNKNOWN_OPTIONALITY_TYPE",
                    message=f"Unrecognised optionality_type {opt.optionality_type!r}",
                    severity=ValidationSeverity.ERROR,
                    field_path=f"optionality.{oid}.optionality_type",
                )
            )
            continue

        # Settlement optionality must offer at least two settlement choices
        if norm is OptionalityType.SETTLEMENT_OPTIONALITY:
            choices = opt.settlement_options or opt.eligible_actions
            if len(choices) < 2:
                issues.append(
                    InstrumentValidationIssue(
                        code="SETTLEMENT_OPTIONALITY_TOO_FEW_CHOICES",
                        message=(
                            f"Settlement optionality {oid!r} requires at least two settlement_options "
                            f"or eligible_actions, got {len(choices)}"
                        ),
                        severity=ValidationSeverity.ERROR,
                        field_path=f"optionality.{oid}.settlement_options",
                    )
                )

        # Multiple-exercise rights with max_exercises < 2 is contradictory
        if norm is OptionalityType.MULTIPLE_EXERCISE_RIGHTS and "max_exercises" in opt.parameters:
            me = opt.parameters["max_exercises"]
            if isinstance(me, bool) or not isinstance(me, int) or me < 2:
                issues.append(
                    InstrumentValidationIssue(
                        code="INVALID_MULTIPLE_EXERCISE_COUNT",
                        message=f"MULTIPLE_EXERCISE_RIGHTS {oid!r} requires max_exercises >= 2, got {me!r}",
                        severity=ValidationSeverity.ERROR,
                        field_path=f"optionality.{oid}.parameters.max_exercises",
                    )
                )

        # Financial exercise without style or rule emits a warning
        if norm is OptionalityType.FINANCIAL_EXERCISE and not (opt.exercise_style or opt.exercise_rule_reference):
            issues.append(
                InstrumentValidationIssue(
                    code="FINANCIAL_EXERCISE_MISSING_STYLE",
                    message=f"Financial exercise optionality {oid!r} should declare exercise_style or exercise_rule_reference",
                    severity=ValidationSeverity.WARNING,
                    field_path=f"optionality.{oid}.exercise_style",
                )
            )

        # Explicit exercise rule without holder reference emits a warning
        if opt.exercise_rule_reference is not None and opt.holder_reference is None:
            issues.append(
                InstrumentValidationIssue(
                    code="OPTIONALITY_MISSING_HOLDER",
                    message=f"Optionality {oid!r} defines exercise_rule_reference without holder_reference",
                    severity=ValidationSeverity.WARNING,
                    field_path=f"optionality.{oid}.holder_reference",
                )
            )

    return InstrumentValidationResult(
        is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
        issues=tuple(issues),
    )
