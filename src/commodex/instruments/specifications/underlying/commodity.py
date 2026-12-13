"""Physical identity keeps grade and location independent."""

from dataclasses import dataclass

from ..identifiers import CommodityId, GradeId, LocationId
from .enums import UnderlyingType


@dataclass(frozen=True, slots=True)
class CommodityUnderlying:
    commodity_id: CommodityId
    grade_id: GradeId | None = None
    location_id: LocationId | None = None

    def __post_init__(self):
        object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        if self.grade_id is not None:
            object.__setattr__(self, "grade_id", GradeId(self.grade_id))
        if self.location_id is not None:
            object.__setattr__(self, "location_id", LocationId(self.location_id))

    @property
    def underlying_type(self):
        if self.location_id:
            return UnderlyingType.COMMODITY_LOCATION
        return UnderlyingType.GRADE if self.grade_id else UnderlyingType.COMMODITY
