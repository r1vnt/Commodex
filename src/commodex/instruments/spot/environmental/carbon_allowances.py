"""Registry-based carbon allowances."""

from dataclasses import dataclass

from ...observables.entitlements import EntitlementKind
from ...observables.entitlements.types import _opt_text
from .environmental_attributes import EnvironmentalAttributeSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonAllowanceSpot(EnvironmentalAttributeSpot):
    attribute_type = "carbon_allowance"
    entitlement_kind = EntitlementKind.CARBON_ALLOWANCE
    compliance_period: str | None = None

    def __post_init__(self):
        EnvironmentalAttributeSpot.__post_init__(self)
        if self.compliance_period is not None:
            object.__setattr__(self, "compliance_period", _opt_text(self.compliance_period, "compliance_period"))
