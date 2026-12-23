"""Carbon allowance forwards: future delivery of transferable emissions allowances.

Allowances are issued by a compliance scheme (through allocation or auction),
so a forward is either on units already issued or on a future issuance.
Units must be eligible for the contract's compliance periods. When the buyer
needs them for surrender, the transfer period must end before the surrender
deadline.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .common import (
    CertificateBatch,
    EnvironmentalForward,
    ForwardSource,
    RetirementKind,
)

__all__ = ["CarbonAllowanceForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonAllowanceForward(EnvironmentalForward):
    scheme: str
    phase: str | None = None

    def __post_init__(self):
        EnvironmentalForward.__post_init__(self)
        object.__setattr__(self, "scheme", _text(self.scheme, "scheme"))
        if self.phase is not None:
            object.__setattr__(self, "phase", _text(self.phase, "phase"))
        if self.source not in (ForwardSource.EXISTING_UNITS, ForwardSource.FUTURE_ISSUANCE):
            raise ForwardValidationError("Allowances are delivered from issued units or a future issuance")
        if not self.criteria.compliance_periods:
            raise ForwardValidationError("State the compliance periods the allowances must be eligible for")
        retirement = self.retirement
        if retirement is not None and retirement.kind is RetirementKind.SURRENDER:
            if retirement.compliance_period not in self.criteria.compliance_periods:
                raise ForwardValidationError("The surrender period must be one of the eligible compliance periods")
            if retirement.deadline is not None and self.transfer_end > retirement.deadline:
                raise ForwardValidationError("Transfer must end before the surrender deadline")

    def extra_problems(self, batch: CertificateBatch) -> list[str]:
        phase = batch.attributes.get("phase")
        if self.phase is not None and phase not in (None, self.phase):
            return [f"phase {phase} is not {self.phase}"]
        return []
