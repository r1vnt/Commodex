"""Registry-based biomethane certificates."""

from dataclasses import dataclass

from ...observables.entitlements import EntitlementKind
from ...observables.entitlements.types import _opt_text
from .environmental_attributes import EnvironmentalAttributeSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class BiomethaneCertificateSpot(EnvironmentalAttributeSpot):
    attribute_type = "biomethane_certificate"
    entitlement_kind = EntitlementKind.RENEWABLE_CERTIFICATE
    production_facility_reference: str | None = None

    def __post_init__(self):
        EnvironmentalAttributeSpot.__post_init__(self)
        if self.production_facility_reference is not None:
            object.__setattr__(self, "production_facility_reference", _opt_text(self.production_facility_reference, "production_facility_reference"))
