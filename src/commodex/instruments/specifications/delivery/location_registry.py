"""Immutable location catalogue supplied separately from product terms."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from ....core.conventions import EffectivePeriod
from .._common import _members
from ..identifiers import LocationId, _text
from .delivery_point import DeliveryPoint


def _active(period, day):
    if period == EffectivePeriod():
        return True
    if day is None:
        raise ValueError("Dated location terms require effective_date")
    return period.contains(day)


@dataclass(frozen=True, slots=True)
class LocationGroup:
    group_id: str
    location_ids: tuple[LocationId, ...]

    def __post_init__(self):
        object.__setattr__(self, "group_id", _text(self.group_id, "group_id"))
        ids = _members(self.location_ids, LocationId)
        if not ids:
            raise ValueError("Empty location group")
        object.__setattr__(self, "location_ids", ids)


@dataclass(frozen=True, slots=True)
class LocationSuspension:
    location_id: LocationId
    effective_period: EffectivePeriod = EffectivePeriod()

    def __post_init__(self):
        object.__setattr__(self, "location_id", LocationId(self.location_id))
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("Expected EffectivePeriod")


@dataclass(frozen=True, slots=True)
class LocationRegistry:
    points: tuple[DeliveryPoint, ...] = ()
    groups: tuple[LocationGroup, ...] = ()
    suspensions: tuple[LocationSuspension, ...] = ()
    _points: Mapping = field(init=False, compare=False, repr=False)
    _groups: Mapping = field(init=False, compare=False, repr=False)

    def __post_init__(self):
        for key, kind in (("points", DeliveryPoint), ("groups", LocationGroup),
                          ("suspensions", LocationSuspension)):
            values = tuple(getattr(self, key))
            if not all(isinstance(item, kind) for item in values):
                raise TypeError(f"Expected {kind.__name__} records")
            object.__setattr__(self, key, values)
        points = {p.location_id: p for p in self.points}
        groups = {g.group_id: g for g in self.groups}
        if len(points) != len(self.points) or len(groups) != len(self.groups):
            raise ValueError("Duplicate location or group identifier")
        referenced = {loc for group in self.groups for loc in group.location_ids}
        referenced.update(s.location_id for s in self.suspensions)
        if unknown := referenced - points.keys():
            raise ValueError(f"Unknown locations {sorted(unknown)}")
        object.__setattr__(self, "_points", MappingProxyType(points))
        object.__setattr__(self, "_groups", MappingProxyType(groups))

    def get(self, location_id) -> DeliveryPoint:
        return self._points[LocationId(location_id)]

    def get_group(self, group_id) -> LocationGroup:
        return self._groups[_text(group_id, "group_id")]

    def is_suspended(self, location_id, effective_date=None) -> bool:
        point = self.get(location_id)
        return any(s.location_id == point.location_id and _active(s.effective_period, effective_date)
                   for s in self.suspensions)

    def with_point(self, point):
        return replace(self, points=(*self.points, point))

    def with_group(self, group):
        return replace(self, groups=(*self.groups, group))

    def suspend(self, location_id, period=EffectivePeriod()):
        return replace(self, suspensions=(*self.suspensions, LocationSuspension(location_id, period)))
