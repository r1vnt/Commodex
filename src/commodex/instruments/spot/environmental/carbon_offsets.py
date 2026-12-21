"""Registry-based carbon offsets."""

from dataclasses import dataclass

from ...observables.entitlements import EntitlementKind
from ...observables.environmental.types import CarbonCreditCategory
from .environmental_attributes import EnvironmentalAttributeSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonOffsetSpot(EnvironmentalAttributeSpot):
    attribute_type = "carbon_offset"
    entitlement_kind = EntitlementKind.CARBON_CREDIT
    credit_category: CarbonCreditCategory | None = None

    def __post_init__(self):
        EnvironmentalAttributeSpot.__post_init__(self)
        if self.credit_category is not None:
            object.__setattr__(self, "credit_category", CarbonCreditCategory(self.credit_category))
