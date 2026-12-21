"""Registry-based renewable fuel credits."""

from dataclasses import dataclass

from ...observables.entitlements import EntitlementKind
from ...observables.entitlements.types import _opt_text
from .environmental_attributes import EnvironmentalAttributeSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class RenewableFuelCreditSpot(EnvironmentalAttributeSpot):
    attribute_type = "renewable_fuel_credit"
    entitlement_kind = EntitlementKind.CUSTOM
    fuel_category: str | None = None

    def __post_init__(self):
        EnvironmentalAttributeSpot.__post_init__(self)
        if self.fuel_category is not None:
            object.__setattr__(self, "fuel_category", _opt_text(self.fuel_category, "fuel_category"))
