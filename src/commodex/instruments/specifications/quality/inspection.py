"""Inspection findings preserve independent evidence and commercial outcomes."""

from dataclasses import dataclass

from ....core.conventions.quality import AttributeEvaluation
from .enums import ComplianceStatus


@dataclass(frozen=True, slots=True)
class QualityFinding:
    requirement: str
    status: ComplianceStatus
    reason: str = ""
    evaluation: AttributeEvaluation | None = None


@dataclass(frozen=True, slots=True)
class QualityValidationResult:
    findings: tuple[QualityFinding, ...]

    def __post_init__(self):
        items = tuple(self.findings)
        if not all(isinstance(item, QualityFinding) for item in items):
            raise TypeError("Expected quality findings")
        object.__setattr__(self, "findings", items)

    @property
    def status(self):
        if not self.findings:
            return ComplianceStatus.INSUFFICIENT_INFORMATION
        for status in (ComplianceStatus.NON_COMPLIANT, ComplianceStatus.INSUFFICIENT_INFORMATION,
                       ComplianceStatus.CONDITIONALLY_COMPLIANT):
            if any(item.status == status for item in self.findings):
                return status
        return ComplianceStatus.COMPLIANT
