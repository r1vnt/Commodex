"""Select only schedule versions effective and available at both cutoffs."""

from ..amendments.types import LifecycleVersion
from .point_in_time import PointInTime, reached


def schedule_versions(history, point: PointInTime):
    versions = []
    for entry in history.entries:
        version = entry.value
        if not isinstance(version, LifecycleVersion):
            continue
        schedule = version.schedule
        revision = version.revision
        if not reached(entry.known_at, point.known_at) or not reached(schedule.as_of, point.known_at):
            break
        if revision and not (
            reached(revision.effective_at, point.effective_at)
            and reached(revision.published_at, point.known_at)
            and reached(revision.recorded_at, point.known_at)
        ):
            break
        if any(not event.is_known_at(point.known_at)
               or not reached(event.occurred_at, point.known_at) for event in schedule.events):
            break
        versions.append(version)
    return tuple(versions)


def get_schedule_as_of(history, effective_at, *, known_at=None):
    versions = schedule_versions(history, PointInTime(effective_at, known_at))
    return versions[-1].schedule if versions else None
