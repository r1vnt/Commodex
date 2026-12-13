"""Rebuild projections from committed outputs without invoking extension code."""

from ..base import _compare_temporal_for_query
from ..state import derive_state
from ..types import _temporal_point


def replay_events(engine, *, as_of=None):
    at = _temporal_point(as_of, "as_of")
    return tuple(receipt.applied_event for receipt in engine.history
                 if at is None or _compare_temporal_for_query(receipt.as_of, at) <= 0)


def rebuild_state(engine, *, as_of=None):
    return derive_state(engine.initial, replay_events(engine, as_of=as_of), as_of=as_of)
