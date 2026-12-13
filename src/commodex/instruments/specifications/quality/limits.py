"""Attribute bounds and named external predicates for joint and conditional terms."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.quality import QualitySpecification as CoreAttribute
from .._common import _members
from ..identifiers import _text
from ..quotation.validation import decimal
from .enums import ComplianceStatus


@dataclass(frozen=True, slots=True)
class QualityLimits:
    """Limits use the parent attribute unit. A standalone target requires equality."""

    minimum: Decimal | None = None
    maximum: Decimal | None = None
    target: Decimal | None = None
    include_minimum: bool = True
    include_maximum: bool = True

    def __post_init__(self):
        if type(self.include_minimum) is not bool or type(self.include_maximum) is not bool:
            raise TypeError("Limit endpoints require booleans")
        for name in ("minimum", "maximum", "target"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, decimal(getattr(self, name), name))
        if self.minimum is not None and self.maximum is not None:
            if self.minimum > self.maximum or (
                self.minimum == self.maximum and not (self.include_minimum and self.include_maximum)
            ):
                raise ValueError("Empty quality range")
        if self.target is not None and not self.contains(self.target):
            raise ValueError("Target outside quality limits")

    def contains(self, value):
        value = decimal(value)
        if self.minimum is None and self.maximum is None:
            return self.target is None or value == self.target
        if self.minimum is not None and value < self.minimum or self.maximum is not None and value > self.maximum:
            return False
        return self.accepts_endpoints(value)

    def accepts_endpoints(self, value):
        """Apply open endpoints and target-only constraints beyond Core's inclusive bounds."""
        if self.minimum is None and self.maximum is None:
            return self.target is None or value == self.target
        return ((self.include_minimum or value != self.minimum)
                and (self.include_maximum or value != self.maximum))

    def as_core(self, attribute_id, unit, **terms):
        return CoreAttribute(attribute_id, unit, target_value=self.target,
                             minimum_value=self.minimum, maximum_value=self.maximum, **terms)


@dataclass(frozen=True, slots=True)
class QualityConstraint:
    """A named predicate receives a read-only mapping of normalised attribute values.

    A false condition skips the predicate. A missing trigger or predicate input
    produces insufficient information. Callables are never stored in definitions.
    """

    predicate_id: str
    attribute_ids: tuple[str, ...]
    when_attribute: str | None = None
    when_equals: str | bool | Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "predicate_id", _text(self.predicate_id, "predicate_id"))
        names = _members(self.attribute_ids, lambda name: _text(name, "attribute_id"))
        if not names:
            raise ValueError("A constraint needs one or more attributes")
        object.__setattr__(self, "attribute_ids", names)
        if (self.when_attribute is None) != (self.when_equals is None):
            raise ValueError("Supply both condition fields or neither")
        if self.when_attribute is not None:
            object.__setattr__(self, "when_attribute", _text(self.when_attribute, "when_attribute"))
            if not isinstance(self.when_equals, (str, bool)):
                object.__setattr__(self, "when_equals", decimal(self.when_equals))

    def evaluate(self, values, predicates):
        from types import MappingProxyType

        if self.when_attribute is not None:
            if self.when_attribute not in values:
                return ComplianceStatus.INSUFFICIENT_INFORMATION
            if values[self.when_attribute] != self.when_equals:
                return None
        if self.predicate_id not in predicates or any(k not in values for k in self.attribute_ids):
            return ComplianceStatus.INSUFFICIENT_INFORMATION
        result = predicates[self.predicate_id](MappingProxyType({k: values[k] for k in self.attribute_ids}))
        if result is None:
            return ComplianceStatus.INSUFFICIENT_INFORMATION
        if type(result) is bool:
            return ComplianceStatus.COMPLIANT if result else ComplianceStatus.NON_COMPLIANT
        return ComplianceStatus(result)
