"""Named physical, virtual and entitlement delivery points."""

from dataclasses import dataclass
from decimal import Decimal
import re

from ....core.calendar.timezones import get_timezone
from ....core.conventions.delivery import DeliveryLocation, LocationType
from .._common import _members
from ..identifiers import CommodityId, LocationId, _text
from ..quotation.validation import decimal
from .enums import DeliveryPointType as PointType

_LOCATION_TYPES = {
    PointType.PHYSICAL_HUB: LocationType.HUB,
    PointType.VIRTUAL_TRADING_POINT: LocationType.HUB,
    PointType.PIPELINE_NODE: LocationType.PIPELINE_POINT,
    PointType.PIPELINE_INTERCONNECTION: LocationType.PIPELINE_POINT,
    PointType.ELECTRICITY_BIDDING_ZONE: LocationType.GRID_ZONE,
    PointType.TERMINAL: LocationType.TERMINAL,
    PointType.STORAGE_FACILITY: LocationType.FACILITY,
    PointType.WAREHOUSE: LocationType.WAREHOUSE,
    PointType.VAULT: LocationType.VAULT,
    PointType.PORT: LocationType.PORT,
    PointType.REFINERY: LocationType.FACILITY,
    PointType.PRODUCTION_FACILITY: LocationType.FACILITY,
    PointType.FARM_OR_COLLECTION_POINT: LocationType.FACILITY,
    PointType.REGISTRY_ACCOUNT: LocationType.REGISTRY,
}


@dataclass(frozen=True, slots=True)
class DeliveryPoint:
    location_id: LocationId
    name: str
    location_type: PointType
    country_code: str | None = None
    jurisdiction: str | None = None
    timezone: str | None = None
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    operator_id: str | None = None
    network_id: str | None = None
    delivery_calendar_id: str | None = None
    operational_calendar_id: str | None = None
    eligible_commodity_ids: tuple[CommodityId, ...] = ()
    region_ids: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "location_id", LocationId(self.location_id))
        object.__setattr__(self, "name", _text(self.name, "name"))
        object.__setattr__(self, "location_type", PointType(self.location_type))
        for key in ("operator_id", "network_id", "jurisdiction", "delivery_calendar_id",
                    "operational_calendar_id", "timezone"):
            if getattr(self, key) is not None:
                object.__setattr__(self, key, _text(getattr(self, key), key))
        if self.country_code is not None:
            code = _text(self.country_code, "country_code").upper()
            if not re.fullmatch("[A-Z]{2}", code):
                raise ValueError("Expected a two-letter country code")
            object.__setattr__(self, "country_code", code)
        if self.timezone is not None:
            get_timezone(self.timezone)
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Supply both latitude and longitude or neither")
        for key, maximum in (("latitude", 90), ("longitude", 180)):
            if getattr(self, key) is not None:
                value = decimal(getattr(self, key), key)
                if not -maximum <= value <= maximum:
                    raise ValueError(f"Invalid {key}")
                object.__setattr__(self, key, value)
        commodities = _members(self.eligible_commodity_ids, CommodityId)
        object.__setattr__(self, "eligible_commodity_ids", commodities)
        object.__setattr__(self, "region_ids", _members(self.region_ids, lambda v: _text(v, "region_id")))

    def as_core_location(self) -> DeliveryLocation:
        """Retain the detailed point classification even for broader Core categories."""
        return DeliveryLocation(
            location_id=self.location_id, name=self.name, country=self.country_code,
            location_type=_LOCATION_TYPES.get(self.location_type, LocationType.CUSTOM),
            operator_id=self.operator_id, timezone=self.timezone,
            region=self.region_ids[0] if len(self.region_ids) == 1 else None,
            parameters={
                "point_type": self.location_type.value, "region_ids": self.region_ids,
                "jurisdiction": self.jurisdiction, "network_id": self.network_id,
                "latitude": self.latitude, "longitude": self.longitude,
                "delivery_calendar_id": self.delivery_calendar_id,
                "operational_calendar_id": self.operational_calendar_id,
                "eligible_commodity_ids": self.eligible_commodity_ids,
            },
        )
