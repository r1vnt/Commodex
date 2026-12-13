"""Evaluate contractual requirements against supplied evidence only."""

from collections.abc import Mapping

from ....core.conventions import EffectivePeriod
from .certification import check_certifications
from .enums import ComplianceStatus as Status
from .inspection import QualityFinding, QualityValidationResult
from .measurement import IncompatibleMeasurement
from .origin import check_origin


def validate_grade(
    grade, measurements, *, origin_id=None, certification_ids=None, effective_date=None,
    predicates=None, differentials=(), approved_origins=(),
) -> QualityValidationResult:
    """Dates, certificates, measurements and predicate implementations come from the caller."""
    if not isinstance(measurements, Mapping):
        raise TypeError("Expected measurements keyed by attribute ID")
    findings = []
    values = {}
    rules = {rule.attribute_id: rule for rule in differentials}
    if grade.effective_period != EffectivePeriod():
        if effective_date is None:
            findings.append(QualityFinding("effective_date", Status.INSUFFICIENT_INFORMATION))
        elif not grade.effective_period.contains(effective_date):
            findings.append(QualityFinding("effective_date", Status.NON_COMPLIANT))
    if grade.origin_id or approved_origins:
        allowed = (grade.origin_id,) if grade.origin_id else approved_origins
        findings.append(QualityFinding("origin", check_origin(allowed, origin_id)))
    if grade.certification_ids:
        status = check_certifications(grade.certification_ids, certification_ids)
        findings.append(QualityFinding("certification", status))
    for attr in grade.attributes:
        key = attr.attribute_id
        evidence = measurements.get(key)
        if evidence is None:
            if attr.required or key in rules:
                findings.append(QualityFinding(key, Status.INSUFFICIENT_INFORMATION, "Missing measurement"))
            continue
        try:
            value = attr.normalise(evidence)
        except IncompatibleMeasurement as exc:
            findings.append(QualityFinding(key, Status.INSUFFICIENT_INFORMATION, str(exc)))
            continue
        values[key] = value
        evaluation = rules[key].evaluate(attr, value) if key in rules else None
        if evaluation is not None and evaluation.rejected:
            status = Status.NON_COMPLIANT
        elif evaluation is not None and evaluation.rejection_action is not None:
            status = Status.CONDITIONALLY_COMPLIANT
        elif attr.accepts(value, evaluation):
            status = Status.COMPLIANT
        elif attr.conditional_on_failure:
            status = Status.CONDITIONALLY_COMPLIANT
        else:
            status = Status.NON_COMPLIANT
        findings.append(QualityFinding(key, status, evaluation=evaluation))
    for rule in grade.constraints:
        status = rule.evaluate(values, predicates or {})
        if status is not None:
            findings.append(QualityFinding(rule.predicate_id, status))
    return QualityValidationResult(tuple(findings))
