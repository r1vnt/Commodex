"""Quality attribute specification model, adjustment rules, and rejection rules.

Thresholds and limits are never hardcoded universally; every acceptable target,
minimum, maximum, adjustment rule, and rejection rule is supplied explicitly by
the product or contract specification.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TypeAlias, cast

from ...calendar.provenance import freeze_audit_value
from .enums import GradeMatchStatus, QualityAdjustmentMode, RejectionAction
from .measurement_basis import QualityMeasurementBasisRule
from .penalties import QualityPenaltyRule, evaluate_quality_penalty
from .premiums import QualityPremiumRule, evaluate_quality_premium

__all__ = [
    "AttributeEvaluation",
    "PiecewiseBand",
    "QualityAdjustmentFormula",
    "QualityAdjustmentResult",
    "QualityAdjustmentRule",
    "QualityRejectionRule",
    "QualitySpecification",
    "evaluate_attribute_specification",
    "evaluate_quality_adjustment",
]

QualityAdjustmentFormula: TypeAlias = Callable[
    [Decimal, Decimal | None, Mapping[str, object]], Decimal
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class PiecewiseBand:
    """One half-open attribute band ``[lower_bound, upper_bound)`` with flat or linear adjustment."""

    lower_bound: Decimal | None
    upper_bound: Decimal | None
    flat_adjustment: Decimal = Decimal(0)
    rate_per_unit: Decimal = Decimal(0)
    reference_value: Decimal | None = None

    def __post_init__(self) -> None:
        lo = _decimal(self.lower_bound, "lower_bound") if self.lower_bound is not None else None
        hi = _decimal(self.upper_bound, "upper_bound") if self.upper_bound is not None else None
        if lo is not None and hi is not None and lo >= hi:
            raise ValueError("PiecewiseBand upper_bound must exceed lower_bound")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "upper_bound", hi)
        object.__setattr__(
            self, "flat_adjustment", _decimal(self.flat_adjustment, "flat_adjustment")
        )
        object.__setattr__(self, "rate_per_unit", _decimal(self.rate_per_unit, "rate_per_unit"))
        if self.reference_value is not None:
            object.__setattr__(
                self, "reference_value", _decimal(self.reference_value, "reference_value")
            )

    def contains(self, value: Decimal) -> bool:
        return (self.lower_bound is None or self.lower_bound <= value) and (
            self.upper_bound is None or value < self.upper_bound
        )


@dataclass(frozen=True, slots=True)
class QualityAdjustmentRule:
    """Contractual adjustment rule supporting all 6 required quality adjustment types."""

    mode: QualityAdjustmentMode | str
    adjustment_unit: str = "currency/unit"
    premium_rule: QualityPremiumRule | None = None
    penalty_rule: QualityPenaltyRule | None = None
    factor: Decimal | None = None
    factor_slope: Decimal = Decimal(0)
    bands: Iterable[PiecewiseBand] = ()
    threshold: Decimal | None = None
    threshold_above: bool = True
    threshold_flat_adjustment: Decimal = Decimal(0)
    threshold_rate_per_unit: Decimal = Decimal(0)
    formula: QualityAdjustmentFormula | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        mode = QualityAdjustmentMode(self.mode)
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "adjustment_unit", _text(self.adjustment_unit, "adjustment_unit"))
        if self.premium_rule is not None and not isinstance(self.premium_rule, QualityPremiumRule):
            raise TypeError("premium_rule must be a QualityPremiumRule")
        if self.penalty_rule is not None and not isinstance(self.penalty_rule, QualityPenaltyRule):
            raise TypeError("penalty_rule must be a QualityPenaltyRule")
        if self.factor is not None:
            object.__setattr__(
                self, "factor", _decimal(self.factor, "factor", allow_negative=False, allow_zero=False)
            )
        object.__setattr__(self, "factor_slope", _decimal(self.factor_slope, "factor_slope"))
        band_tuple = tuple(self.bands)
        if not all(isinstance(b, PiecewiseBand) for b in band_tuple):
            raise TypeError("bands must contain PiecewiseBand instances")
        object.__setattr__(self, "bands", band_tuple)
        if self.threshold is not None:
            object.__setattr__(self, "threshold", _decimal(self.threshold, "threshold"))
        if type(self.threshold_above) is not bool:
            raise TypeError("threshold_above must be a bool")
        object.__setattr__(
            self,
            "threshold_flat_adjustment",
            _decimal(self.threshold_flat_adjustment, "threshold_flat_adjustment"),
        )
        object.__setattr__(
            self,
            "threshold_rate_per_unit",
            _decimal(self.threshold_rate_per_unit, "threshold_rate_per_unit"),
        )
        if self.formula is not None and not callable(self.formula):
            raise TypeError("formula must be callable")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

        if mode is QualityAdjustmentMode.ADDITIVE_PREMIUM and self.premium_rule is None:
            raise ValueError("ADDITIVE_PREMIUM requires premium_rule")
        if mode is QualityAdjustmentMode.ADDITIVE_PENALTY and self.penalty_rule is None:
            raise ValueError("ADDITIVE_PENALTY requires penalty_rule")
        if mode is QualityAdjustmentMode.MULTIPLICATIVE_FACTOR and self.factor is None:
            raise ValueError("MULTIPLICATIVE_FACTOR requires factor")
        if mode is QualityAdjustmentMode.PIECEWISE and not band_tuple:
            raise ValueError("PIECEWISE adjustment requires at least one PiecewiseBand")
        if mode is QualityAdjustmentMode.THRESHOLD and self.threshold is None:
            raise ValueError("THRESHOLD adjustment requires threshold")
        if mode is QualityAdjustmentMode.CUSTOM_FORMULA and self.formula is None:
            raise ValueError("CUSTOM_FORMULA adjustment requires formula callable")


@dataclass(frozen=True, slots=True)
class QualityAdjustmentResult:
    """Computed adjustment output from a :class:`QualityAdjustmentRule`."""

    mode: QualityAdjustmentMode
    value: Decimal
    adjustment_unit: str
    is_multiplicative: bool


def evaluate_quality_adjustment(
    rule: QualityAdjustmentRule,
    measured_value: Decimal | int,
    *,
    target_value: Decimal | int | None = None,
) -> QualityAdjustmentResult:
    """Evaluate any of the 6 contractual quality adjustment types."""
    if not isinstance(rule, QualityAdjustmentRule):
        raise TypeError("rule must be a QualityAdjustmentRule")
    m = _decimal(measured_value, "measured_value")
    t = _decimal(target_value, "target_value") if target_value is not None else None
    mode = cast(QualityAdjustmentMode, rule.mode)

    if mode is QualityAdjustmentMode.ADDITIVE_PREMIUM:
        assert rule.premium_rule is not None
        val = evaluate_quality_premium(rule.premium_rule, m)
        return QualityAdjustmentResult(mode, val, rule.premium_rule.adjustment_unit, False)

    if mode is QualityAdjustmentMode.ADDITIVE_PENALTY:
        assert rule.penalty_rule is not None
        val = evaluate_quality_penalty(rule.penalty_rule, m)
        return QualityAdjustmentResult(mode, val, rule.penalty_rule.adjustment_unit, False)

    if mode is QualityAdjustmentMode.MULTIPLICATIVE_FACTOR:
        assert rule.factor is not None
        delta = (m - t) if t is not None else Decimal(0)
        factor = rule.factor + rule.factor_slope * delta
        if factor <= 0:
            raise ValueError(f"Computed multiplicative quality factor {factor} must be positive")
        return QualityAdjustmentResult(mode, factor, "dimensionless", True)

    if mode is QualityAdjustmentMode.PIECEWISE:
        for band in rule.bands:
            if band.contains(m):
                ref = band.reference_value if band.reference_value is not None else (t or Decimal(0))
                val = band.flat_adjustment + band.rate_per_unit * (m - ref)
                return QualityAdjustmentResult(mode, val, rule.adjustment_unit, False)
        return QualityAdjustmentResult(mode, Decimal(0), rule.adjustment_unit, False)

    if mode is QualityAdjustmentMode.THRESHOLD:
        assert rule.threshold is not None
        breach = (m - rule.threshold) if rule.threshold_above else (rule.threshold - m)
        if breach <= 0:
            return QualityAdjustmentResult(mode, Decimal(0), rule.adjustment_unit, False)
        val = rule.threshold_flat_adjustment + rule.threshold_rate_per_unit * breach
        return QualityAdjustmentResult(mode, val, rule.adjustment_unit, False)

    # QualityAdjustmentMode.CUSTOM_FORMULA
    assert rule.formula is not None
    val = _decimal(rule.formula(m, t, rule.parameters), "custom quality adjustment")
    return QualityAdjustmentResult(mode, val, rule.adjustment_unit, False)


@dataclass(frozen=True, slots=True)
class QualityRejectionRule:
    """Contractual rejection thresholds and action when an attribute breaches limits."""

    minimum_limit: Decimal | None = None
    maximum_limit: Decimal | None = None
    action: RejectionAction | str = RejectionAction.REJECT
    allow_waiver: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        lo = _decimal(self.minimum_limit, "minimum_limit") if self.minimum_limit is not None else None
        hi = _decimal(self.maximum_limit, "maximum_limit") if self.maximum_limit is not None else None
        if lo is None and hi is None:
            raise ValueError("QualityRejectionRule requires minimum_limit, maximum_limit, or both")
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("minimum_limit cannot exceed maximum_limit")
        object.__setattr__(self, "minimum_limit", lo)
        object.__setattr__(self, "maximum_limit", hi)
        object.__setattr__(self, "action", RejectionAction(self.action))
        if type(self.allow_waiver) is not bool:
            raise TypeError("allow_waiver must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def is_breached(self, measured_value: Decimal) -> bool:
        if self.minimum_limit is not None and measured_value < self.minimum_limit:
            return True
        if self.maximum_limit is not None and measured_value > self.maximum_limit:
            return True
        return False


@dataclass(frozen=True, slots=True)
class QualitySpecification:
    """Contractual specification for one physical commodity quality attribute."""

    attribute_id: str
    measurement_unit: str
    target_value: Decimal | None = None
    minimum_value: Decimal | None = None
    maximum_value: Decimal | None = None
    measurement_method: str | None = None
    adjustment_rule: QualityAdjustmentRule | None = None
    rejection_rule: QualityRejectionRule | None = None
    basis: QualityMeasurementBasisRule | None = None
    mandatory: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "attribute_id", _text(self.attribute_id, "attribute_id"))
        object.__setattr__(
            self, "measurement_unit", _text(self.measurement_unit, "measurement_unit")
        )
        t = _decimal(self.target_value, "target_value") if self.target_value is not None else None
        lo = _decimal(self.minimum_value, "minimum_value") if self.minimum_value is not None else None
        hi = _decimal(self.maximum_value, "maximum_value") if self.maximum_value is not None else None
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("minimum_value cannot exceed maximum_value")
        if t is not None and lo is not None and t < lo:
            raise ValueError("target_value cannot be below minimum_value")
        if t is not None and hi is not None and t > hi:
            raise ValueError("target_value cannot exceed maximum_value")
        object.__setattr__(self, "target_value", t)
        object.__setattr__(self, "minimum_value", lo)
        object.__setattr__(self, "maximum_value", hi)
        object.__setattr__(
            self, "measurement_method", _opt_text(self.measurement_method, "measurement_method")
        )
        if self.adjustment_rule is not None and not isinstance(
            self.adjustment_rule, QualityAdjustmentRule
        ):
            raise TypeError("adjustment_rule must be a QualityAdjustmentRule")
        if self.rejection_rule is not None and not isinstance(
            self.rejection_rule, QualityRejectionRule
        ):
            raise TypeError("rejection_rule must be a QualityRejectionRule")
        if self.basis is not None and not isinstance(self.basis, QualityMeasurementBasisRule):
            raise TypeError("basis must be a QualityMeasurementBasisRule")
        if type(self.mandatory) is not bool:
            raise TypeError("mandatory must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class AttributeEvaluation:
    """Evaluation of one measured quality attribute against its :class:`QualitySpecification`."""

    attribute_id: str
    measured_value: Decimal
    measurement_unit: str
    within_spec: bool
    rejected: bool
    status: GradeMatchStatus
    rejection_action: RejectionAction | None = None
    adjustment: QualityAdjustmentResult | None = None


def evaluate_attribute_specification(
    spec: QualitySpecification,
    measured_value: Decimal | int,
) -> AttributeEvaluation:
    """Evaluate ``measured_value`` against ``spec`` bounds, rejection rules, and adjustment rules."""
    if not isinstance(spec, QualitySpecification):
        raise TypeError("spec must be a QualitySpecification")
    m = _decimal(measured_value, "measured_value")

    within = True
    if spec.minimum_value is not None and m < spec.minimum_value:
        within = False
    if spec.maximum_value is not None and m > spec.maximum_value:
        within = False

    rejected = False
    rej_action: RejectionAction | None = None
    if spec.rejection_rule is not None and spec.rejection_rule.is_breached(m):
        rej_action = cast(RejectionAction, spec.rejection_rule.action)
        rejected = rej_action is RejectionAction.REJECT

    adj = (
        evaluate_quality_adjustment(spec.adjustment_rule, m, target_value=spec.target_value)
        if spec.adjustment_rule is not None
        else None
    )

    if rejected:
        status = GradeMatchStatus.REJECTED
    elif rej_action is RejectionAction.DOWNGRADE:
        status = GradeMatchStatus.DOWNGRADED
    elif within:
        status = GradeMatchStatus.ON_SPEC
    else:
        status = GradeMatchStatus.OFF_SPEC_ADJUSTABLE

    return AttributeEvaluation(
        attribute_id=spec.attribute_id,
        measured_value=m,
        measurement_unit=spec.measurement_unit,
        within_spec=within,
        rejected=rejected,
        status=status,
        rejection_action=rej_action,
        adjustment=adj,
    )
