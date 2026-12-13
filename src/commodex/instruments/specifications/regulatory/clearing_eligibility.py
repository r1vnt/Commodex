"""Externally supplied regulatory clearing requirement and eligibility metadata."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ....core.conventions.types import EffectivePeriod
from ..identifiers import _text
from .jurisdiction import ExemptionReference

__all__ = [
    "ClearingEligibilitySpecification",
    "ClearingRequirementStatus",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


class ClearingRequirementStatus(StrEnum):
    """Externally supplied regulatory clearing mandate/eligibility classification."""

    MANDATORY = "mandatory"
    VOLUNTARY_ELIGIBLE = "voluntary_eligible"
    EXEMPT = "exempt"
    NOT_ELIGIBLE = "not_eligible"
    UNKNOWN_EXTERNAL = "unknown_external"


@dataclass(frozen=True, slots=True)
class ClearingEligibilitySpecification:
    """Data socket for externally supplied regulatory clearing requirements."""

    status: ClearingRequirementStatus | str = ClearingRequirementStatus.UNKNOWN_EXTERNAL
    regime_id: str | None = None
    jurisdiction_code: str | None = None
    eligible_clearing_houses: tuple[str, ...] = ()
    effective_period: EffectivePeriod | None = None
    exemptions: tuple[ExemptionReference, ...] = ()
    provider_id: str | None = None
    rule_version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", ClearingRequirementStatus(self.status))
        object.__setattr__(self, "regime_id", _opt_text(self.regime_id, "regime_id"))
        jc = _opt_text(self.jurisdiction_code, "jurisdiction_code")
        object.__setattr__(self, "jurisdiction_code", jc.upper() if jc is not None else None)
        ccps = tuple(dict.fromkeys(_text(c, "eligible_clearing_houses[]") for c in self.eligible_clearing_houses))
        object.__setattr__(self, "eligible_clearing_houses", ccps)
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        ex = tuple(self.exemptions)
        if any(not isinstance(e, ExemptionReference) for e in ex):
            raise TypeError("exemptions must contain ExemptionReference instances")
        object.__setattr__(self, "exemptions", ex)
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "rule_version", _opt_text(self.rule_version, "rule_version"))
