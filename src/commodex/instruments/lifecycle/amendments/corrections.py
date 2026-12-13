"""Retrospective revisions retain the original event's evidence."""

from .types import Amendment, AmendmentKind


def correct_event(event_id, *, payload=None, occurred_at=None, scheduled_at=None, **details):
    changes = {"payload": payload or {}}
    if occurred_at is not None:
        from ..types import _temporal_point

        changes["occurred_at"] = _temporal_point(occurred_at, "occurred_at")
    return Amendment(kind=AmendmentKind.CORRECTION, event_ids=(event_id,),
                     new_dates={} if scheduled_at is None else {event_id: scheduled_at},
                     changes=changes, **details)
