"""Instrument quality evidence and explicitly declared grade relationships."""

from enum import StrEnum


class QualityAttributeType(StrEnum):
    NUMERICAL = "numerical"
    RANGE = "range"
    CATEGORICAL = "categorical"
    BOOLEAN = "boolean"
    ENUMERATED = "enumerated"
    COMPOSITION = "composition"
    MEASURED_QUANTITY = "measured_quantity"
    PHYSICAL_DIMENSION = "physical_dimension"
    DOCUMENTARY = "documentary"
    ELIGIBILITY = "eligibility"


class ComplianceStatus(StrEnum):
    COMPLIANT = "compliant"
    CONDITIONALLY_COMPLIANT = "conditionally_compliant"
    NON_COMPLIANT = "non_compliant"
    INSUFFICIENT_INFORMATION = "insufficient_information"


class GradeEquivalenceType(StrEnum):
    EXACT = "exact"
    CONDITIONAL = "conditional"
    PERMITTED_SUBSTITUTION = "permitted_substitution"
    NON_EQUIVALENT = "non_equivalent"
    UNKNOWN = "unknown"
