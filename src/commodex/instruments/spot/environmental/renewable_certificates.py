"""Registry-based renewable certificates."""

from dataclasses import dataclass

from ...observables.entitlements import EntitlementKind
from ...observables.environmental.types import CertificateKind
from .environmental_attributes import EnvironmentalAttributeSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class RenewableCertificateSpot(EnvironmentalAttributeSpot):
    attribute_type = "renewable_certificate"
    entitlement_kind = EntitlementKind.RENEWABLE_CERTIFICATE
    certificate_kind: CertificateKind | None = None

    def __post_init__(self):
        EnvironmentalAttributeSpot.__post_init__(self)
        if self.certificate_kind is not None:
            object.__setattr__(self, "certificate_kind", CertificateKind(self.certificate_kind))
