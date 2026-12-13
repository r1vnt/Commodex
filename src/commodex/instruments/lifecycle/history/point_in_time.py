"""Effective time selects contractual facts. Knowledge time selects available evidence."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from types import MappingProxyType

from ....core.calendar.versioning import get_version_as_of
from ..base import _compare_temporal_for_query
from ..types import TemporalPoint, _temporal_point


def reached(value, cutoff):
    return value is None or _compare_temporal_for_query(value, cutoff) <= 0


@dataclass(frozen=True, slots=True)
class PointInTime:
    """A date-only knowledge query includes the entire UTC civil date."""

    effective_at: TemporalPoint
    known_at: TemporalPoint | None = None

    def __post_init__(self):
        effective = _temporal_point(self.effective_at, "effective_at")
        if effective is None:
            raise ValueError("An effective time is required")
        object.__setattr__(self, "effective_at", effective)
        object.__setattr__(self, "known_at", _temporal_point(self.known_at, "known_at") or effective)

    def visible(self, event):
        return (event.is_known_at(self.known_at)
                and reached(event.occurred_at, self.known_at)
                and reached(event.occurred_at, self.effective_at)
                and reached(event.effective_at, self.effective_at))

    @property
    def effective_date(self):
        return self.effective_at if type(self.effective_at) is date else self.effective_at.value.date()

    @property
    def cutoff(self):
        if type(self.known_at) is date:
            return datetime.combine(self.known_at, time.max, UTC)
        return self.known_at.value


@dataclass(frozen=True, slots=True)
class HistoricalReferences:
    specification_id: str | None
    specification_version: str | None
    specification_fingerprint: str | None
    calendar_versions: Mapping[str, str]
    calendar_hashes: Mapping[str, str]

    def __post_init__(self):
        for name in ("calendar_versions", "calendar_hashes"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))


def resolve_references(point, schedule, *, specification_id=None, specification_store=None,
                       calendars=None):
    """Retain pinned versions and fail on drift from explicitly requested historical stores."""
    version = schedule.specification_version if schedule else None
    versions = dict(schedule.calendar_versions) if schedule else {}
    hashes = {}
    digest = None
    if specification_store is not None:
        if not specification_id:
            raise ValueError("Supply the specification ID for historical lookup")
        record = specification_store.get_version_as_of(
            specification_id, point.effective_date, point.cutoff, recorded_as_of=point.cutoff,
        ).record
        if version and version != record.product_specification_version:
            raise ValueError("Schedule and historical product specification versions disagree")
        version = record.product_specification_version
        digest = record.specification_fingerprint
        for key, pinned in record.calendar_references.items():
            if pinned and versions.setdefault(key, pinned) != pinned:
                raise ValueError(f"Conflicting calendar version for {key}")
    for key, source in (calendars or {}).items():
        calendar = get_version_as_of(source, point.cutoff, effective_date=point.effective_date,
                                     calendar_id=key, recorded_as_of=point.cutoff)
        if versions.setdefault(key, calendar.version_id) != calendar.version_id:
            raise ValueError(f"Historical calendar differs from the pinned version for {key}")
        hashes[key] = calendar.content_hash
    return HistoricalReferences(specification_id, version, digest, versions, hashes)
