"""Core physical quality convention types uniting specifications, grading, and assays."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import UTCTimestamp
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .enums import CommodityQualitySector, GradeMatchStatus
from .grading import GradeDefinition
from .measurement_basis import QualityMeasurementBasisRule
from .specifications import (
    AttributeEvaluation,
    QualitySpecification,
    evaluate_attribute_specification,
)
from .substitution import QualitySubstitutionRule
from .tolerances import SplittingLimitRule

__all__ = [
    "QualityContext",
    "QualityConvention",
    "QualityEvaluationResult",
    "QualityReference",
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


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class QualityReference:
    """Explicit identifier and optional version for a quality convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class QualityContext:
    """Contextual inputs for evaluating or resolving a physical quality convention."""

    contract_id: str | None = None
    commodity_id: str | None = None
    delivery_location: str | None = None
    sample_date: date | None = None
    as_of: datetime | None = None
    convention_context: ConventionContext | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in ("contract_id", "commodity_id", "delivery_location"):
            object.__setattr__(self, attr, _opt_text(getattr(self, attr), attr))
        if self.sample_date is not None:
            _exact_date(self.sample_date, "sample_date")
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.convention_context is not None and not isinstance(
            self.convention_context, ConventionContext
        ):
            raise TypeError("convention_context must be a ConventionContext")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class QualityEvaluationResult:
    """Aggregated result of evaluating measured attributes against a :class:`QualityConvention`."""

    convention_id: ConventionId
    reference_version: ConventionVersion
    status: GradeMatchStatus
    accepted: bool
    evaluations: tuple[AttributeEvaluation, ...]
    total_additive_adjustment: Decimal
    multiplicative_factor: Decimal
    missing_mandatory_attributes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class QualityConvention:
    """Contract-supplied quality specification convention for a physical commodity."""

    convention_id: ConventionId | str
    version: ConventionVersion | str
    commodity_id: str
    specifications: Iterable[QualitySpecification]
    sector: CommodityQualitySector | str | None = None
    measurement_basis: QualityMeasurementBasisRule | None = None
    grades: Iterable[GradeDefinition] = ()
    splitting_limits: Iterable[SplittingLimitRule] = ()
    substitution_rule: QualitySubstitutionRule | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        object.__setattr__(self, "commodity_id", _text(self.commodity_id, "commodity_id"))

        specs = tuple(self.specifications)
        if not specs:
            raise ValueError("QualityConvention requires at least one QualitySpecification")
        if not all(isinstance(s, QualitySpecification) for s in specs):
            raise TypeError("specifications must contain QualitySpecification instances")
        if len({s.attribute_id for s in specs}) != len(specs):
            raise ValueError("Duplicate attribute_id in QualityConvention specifications")
        object.__setattr__(self, "specifications", specs)

        if self.sector is not None:
            object.__setattr__(self, "sector", CommodityQualitySector(self.sector))
        if self.measurement_basis is not None and not isinstance(
            self.measurement_basis, QualityMeasurementBasisRule
        ):
            raise TypeError("measurement_basis must be a QualityMeasurementBasisRule")

        grade_tuple = tuple(self.grades)
        if not all(isinstance(g, GradeDefinition) for g in grade_tuple):
            raise TypeError("grades must contain GradeDefinition instances")
        object.__setattr__(self, "grades", grade_tuple)

        split_tuple = tuple(self.splitting_limits)
        if not all(isinstance(r, SplittingLimitRule) for r in split_tuple):
            raise TypeError("splitting_limits must contain SplittingLimitRule instances")
        object.__setattr__(self, "splitting_limits", split_tuple)

        if self.substitution_rule is not None and not isinstance(
            self.substitution_rule, QualitySubstitutionRule
        ):
            raise TypeError("substitution_rule must be a QualitySubstitutionRule")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> QualityReference:
        return QualityReference(self.convention_id, self.version)

    def evaluate(
        self,
        measurements: Mapping[str, Decimal | int],
    ) -> QualityEvaluationResult:
        """Evaluate ``measurements`` against all specifications on this convention."""
        if not isinstance(measurements, Mapping):
            raise TypeError("measurements must be a mapping of attribute_id to Decimal/int")

        evals: list[AttributeEvaluation] = []
        missing: list[str] = []
        additive_total = Decimal(0)
        mult_factor = Decimal(1)

        for spec in self.specifications:
            if spec.attribute_id not in measurements:
                if spec.mandatory:
                    missing.append(spec.attribute_id)
                continue
            ev = evaluate_attribute_specification(spec, measurements[spec.attribute_id])
            evals.append(ev)
            if ev.adjustment is not None:
                if ev.adjustment.is_multiplicative:
                    mult_factor *= ev.adjustment.value
                else:
                    additive_total += ev.adjustment.value

        if missing or any(ev.rejected for ev in evals):
            status = GradeMatchStatus.REJECTED
            accepted = False
        elif any(ev.status is GradeMatchStatus.DOWNGRADED for ev in evals):
            status = GradeMatchStatus.DOWNGRADED
            accepted = True
        elif all(ev.within_spec for ev in evals):
            status = GradeMatchStatus.ON_SPEC
            accepted = True
        else:
            status = GradeMatchStatus.OFF_SPEC_ADJUSTABLE
            accepted = True

        return QualityEvaluationResult(
            convention_id=cast(ConventionId, self.convention_id),
            reference_version=cast(ConventionVersion, self.version),
            status=status,
            accepted=accepted,
            evaluations=tuple(evals),
            total_additive_adjustment=additive_total,
            multiplicative_factor=mult_factor,
            missing_mandatory_attributes=tuple(missing),
        )

    def validate_quality(
        self,
        measurements: Mapping[str, Decimal],
        *,
        context: ConventionContext | None = None,
    ) -> None:
        """Satisfy :class:`QualityConventionProtocol`: raise ``ValueError`` when rejected."""
        _ = context
        res = self.evaluate(measurements)
        if not res.accepted:
            if res.missing_mandatory_attributes:
                raise ValueError(
                    f"Missing mandatory quality attributes: "
                    f"{', '.join(res.missing_mandatory_attributes)}"
                )
            rejected_ids = [ev.attribute_id for ev in res.evaluations if ev.rejected]
            raise ValueError(
                f"Quality measurements rejected on attributes: {', '.join(rejected_ids)}"
            )
