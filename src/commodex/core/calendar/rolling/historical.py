"""Historical queries return published immutable revisions, never current reconstructions."""

from ..lifecycle.types import instant
from .registry import _snapshot, get_roll_schedule_as_of, reconstruct_roll_schedule


def list_roll_revisions(schedule_id, *, registry=None, as_of=None):
    cutoff = None if as_of is None else instant(as_of)
    return tuple(
        sorted(
            (
                s
                for s in _snapshot(registry).schedules
                if s.schedule_id == schedule_id
                and (
                    cutoff is None
                    or s.as_of <= cutoff
                    and s.recorded_at is not None
                    and s.recorded_at <= cutoff
                )
            ),
            key=lambda s: s.revision,
        )
    )


def compare_roll_revisions(before, after):
    left = {step.step_id: step for step in before.steps}
    right = {step.step_id: step for step in after.steps}
    return {
        "before": before.content_hash,
        "after": after.content_hash,
        "added": tuple(sorted(right.keys() - left.keys())),
        "removed": tuple(sorted(left.keys() - right.keys())),
        "changed": tuple(
            sorted(key for key in left.keys() & right.keys() if left[key] != right[key])
        ),
        "status": (before.status, after.status),
        "as_of": (before.as_of, after.as_of),
    }


__all__ = (
    "compare_roll_revisions",
    "get_roll_schedule_as_of",
    "list_roll_revisions",
    "reconstruct_roll_schedule",
)
