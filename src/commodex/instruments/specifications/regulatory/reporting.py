"""Externally supplied transaction-reporting eligibility metadata."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ....core.conventions.types import EffectivePeriod
from ..identifiers import _text
from .jurisdiction import ExemptionReference

__all__ = [
    "ReportingEligibilitySpecification",
    "ReportingRequirementStatus",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


class ReportingRequirementStatus(StrEnum):
    """Externally supplied transaction-reporting eligibility status."""

    REPORTABLE = "reportable"
    EXEMPT = "exempt"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN_EXTERNAL = "unknown_external"


@dataclass(frozen=True, slots=True)
class ReportingEligibilitySpecification:
    """Data socket for externally supplied transaction-reporting metadata."""

    regime_id: str
    status: ReportingRequirementStatus | str = ReportingRequirementStatus.UNKNOWN_EXTERNAL
    jurisdiction_code: str | None = None
    product_identifier_scheme: str | None = None
    product_identifier: str | None = None
    repository_id: str | None = None
    effective_period: EffectivePeriod | None = None
    exemptions: tuple[ExemptionReference, ...] = ()
    provider_id: str | None = None
    rule_version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "regime_id", _text(self.regime_id, "regime_id"))
        object.__setattr__(self, "status", ReportingRequirementStatus(self.status))
        jc = _opt_text(self.jurisdiction_code, "jurisdiction_code")
        object.__setattr__(self, "jurisdiction_code", jc.upper() if jc is not None else None)
        object.__setattr__(
            self,
            "product_identifier_scheme",
            _opt_text(self.product_identifier_scheme, "product_identifier_scheme"),
        )
        object.__setattr__(self, "product_identifier", _opt_text(self.product_identifier, "product_identifier"))
        object.__setattr__(self, "repository_id", _opt_text(self.repository_id, "repository_id"))
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        ex = tuple(self.exemptions)
        if any(not isinstance(e, ExemptionReference) for e in ex):
            raise TypeError("exemptions must contain ExemptionReference instances")
        object.__setattr__(self, "exemptions", ex)
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "rule_version", _opt_text(self.rule_version, "rule_version"))
