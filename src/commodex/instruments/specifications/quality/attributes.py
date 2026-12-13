"""Typed requirements for numerical, documentary, categorical and composition data."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from ....core.conventions.quality import QualityMeasurementBasisRule
from ....core.conventions.quality import evaluate_attribute_specification
from ..identifiers import _text
from ..quotation.validation import decimal
from .enums import QualityAttributeType as Kind
from .limits import QualityLimits
from .measurement import IncompatibleMeasurement, QualityMeasurement, measurement_terms


@dataclass(frozen=True, slots=True)
class QualityAttributeSpec:
    attribute_id: str
    attribute_type: Kind = Kind.NUMERICAL
    unit: str | None = None
    basis: str | QualityMeasurementBasisRule | None = None
    limits: QualityLimits = QualityLimits()
    allowed_values: tuple[str | bool | int, ...] = ()
    components: tuple[QualityAttributeSpec, ...] = ()
    total: Decimal | None = None
    required: bool = True
    conditional_on_failure: bool = False

    def __post_init__(self):
        object.__setattr__(self, "attribute_id", _text(self.attribute_id, "attribute_id"))
        object.__setattr__(self, "attribute_type", Kind(self.attribute_type))
        if type(self.required) is not bool or type(self.conditional_on_failure) is not bool:
            raise TypeError("Attribute flags must be booleans")
        if not isinstance(self.limits, QualityLimits):
            raise TypeError("Expected QualityLimits")
        if isinstance(self.allowed_values, str):
            raise TypeError("Expected a collection of permitted values")
        choices = tuple(self.allowed_values)
        if any(type(v) not in (str, bool, int) for v in choices):
            raise TypeError("Expected text, integer or boolean choices")
        if self.attribute_type in (Kind.BOOLEAN, Kind.ELIGIBILITY) and any(type(v) is not bool for v in choices):
            raise TypeError("Boolean and eligibility choices must be booleans")
        object.__setattr__(self, "allowed_values", choices)
        parts = tuple(self.components)
        object.__setattr__(self, "components", parts)
        if self.is_numeric or self.attribute_type == Kind.COMPOSITION:
            unit, basis = measurement_terms(self.unit, self.basis)
            object.__setattr__(self, "unit", unit)
            object.__setattr__(self, "basis", basis)
            if choices:
                raise ValueError("Numerical terms use limits instead of choices")
        elif self.unit is not None or self.basis is not None:
            raise ValueError("Non-numerical attributes cannot carry measurement units")
        if not self.is_numeric and self.limits != QualityLimits():
            raise ValueError("Only numerical attributes accept limits")
        if self.attribute_type == Kind.COMPOSITION:
            if not parts or not all(isinstance(p, QualityAttributeSpec) and p.is_numeric for p in parts):
                raise ValueError("Specify numerical composition components")
            if len({p.attribute_id for p in parts}) != len(parts):
                raise ValueError("Duplicate composition component")
            if any((p.unit, p.basis) != (self.unit, self.basis) for p in parts):
                raise ValueError("Composition component specifications must share a unit and basis")
            if self.total is not None:
                total = decimal(self.total, "total")
                if total <= 0:
                    raise ValueError("Composition total must be positive")
                object.__setattr__(self, "total", total)
        elif parts or self.total is not None:
            raise ValueError("Component terms require a composition")
        if self.attribute_type == Kind.ENUMERATED and not choices:
            raise ValueError("Enumerated attributes require allowed_values")

    @property
    def is_numeric(self):
        return self.attribute_type in (Kind.NUMERICAL, Kind.RANGE, Kind.MEASURED_QUANTITY,
                                      Kind.PHYSICAL_DIMENSION)

    def normalise(self, evidence):
        if self.is_numeric:
            if not isinstance(evidence, QualityMeasurement):
                raise IncompatibleMeasurement("Expected a unit-bearing measurement")
            return evidence.value_in(self.unit, self.basis)
        if self.attribute_type == Kind.COMPOSITION:
            if not isinstance(evidence, Mapping):
                raise IncompatibleMeasurement("Expected component measurements")
            names = {part.attribute_id for part in self.components}
            if self.total is not None and set(evidence) - names:
                raise IncompatibleMeasurement("Undeclared components in a closed composition")
            values = {}
            for part in self.components:
                if evidence.get(part.attribute_id) is None:
                    if part.required or self.total is not None:
                        raise IncompatibleMeasurement(f"Missing component {part.attribute_id}")
                    continue
                values[part.attribute_id] = part.normalise(evidence[part.attribute_id])
            if not values:
                raise IncompatibleMeasurement("Missing composition")
            return MappingProxyType(values)
        if self.attribute_type in (Kind.BOOLEAN, Kind.ELIGIBILITY):
            if type(evidence) is not bool:
                raise IncompatibleMeasurement("Expected a boolean")
        elif type(evidence) not in (str, int) or isinstance(evidence, str) and not evidence.strip():
            raise IncompatibleMeasurement("Expected a nonempty category or document identifier")
        return evidence

    def accepts(self, value, evaluation=None):
        if self.is_numeric:
            if evaluation is None:
                rule = self.limits.as_core(self.attribute_id, self.unit)
                evaluation = evaluate_attribute_specification(rule, value)
            return evaluation.within_spec and self.limits.accepts_endpoints(value)
        if self.attribute_type == Kind.COMPOSITION:
            return (
                all(v >= 0 for v in value.values())
                and all(p.accepts(value[p.attribute_id]) for p in self.components if p.attribute_id in value)
                and (self.total is None or sum(value.values()) == self.total)
            )
        if self.attribute_type == Kind.ELIGIBILITY and not self.allowed_values:
            return value
        return not self.allowed_values or any(
            type(value) is type(choice) and value == choice for choice in self.allowed_values
        )
