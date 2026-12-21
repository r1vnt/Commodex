"""Independent location roles. LocationReference also accepts custom location types."""

from dataclasses import dataclass, fields
from enum import StrEnum

from ...specifications.delivery.enums import DeliveryPointType
from ..references import LocationReference


class AdditionalLocationType(StrEnum):
    GAS_ENTRY = "gas_entry"
    GAS_EXIT = "gas_exit"
    MINE = "mine"
    MILL = "mill"
    SILO = "silo"
    PROCESSING_PLANT = "processing_plant"
    OFFSHORE_LOADING = "offshore_loading"


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryLocations:
    commercial: LocationReference
    geography: LocationReference | None = None
    benchmark: LocationReference | None = None
    facility: LocationReference | None = None

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if value is None and field.name != "commercial":
                continue
            if not isinstance(value, LocationReference):
                raise TypeError(f"Expected a location reference for {field.name}")


__all__ = ["AdditionalLocationType", "DeliveryPointType", "DeliveryLocations", "LocationReference"]
