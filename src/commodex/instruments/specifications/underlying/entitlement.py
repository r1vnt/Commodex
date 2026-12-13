"""Environmental rights and physical capacity entitlements."""

from dataclasses import dataclass

from ..identifiers import LocationId, _text
from .enums import UnderlyingType


@dataclass(frozen=True, slots=True)
class EntitlementUnderlying:
    entitlement_id: str
    scheme_id: str
    underlying_type: UnderlyingType = UnderlyingType.ENTITLEMENT
    location_id: LocationId | None = None

    def __post_init__(self):
        kind = UnderlyingType(self.underlying_type)
        if kind not in (UnderlyingType.ENTITLEMENT, UnderlyingType.CAPACITY):
            raise ValueError("Expected an environmental or capacity entitlement")
        object.__setattr__(self, "underlying_type", kind)
        for name in ("entitlement_id", "scheme_id"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.location_id is not None:
            object.__setattr__(self, "location_id", LocationId(self.location_id))
