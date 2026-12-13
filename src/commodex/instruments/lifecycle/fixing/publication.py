"""Benchmark publication lifecycle event recording (Section 12.2)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.types import ObservedEvent
from ..types import _utc_instant
from .types import FixingActionResult, FixingEventKind, FixingState

__all__ = ("record_benchmark_publication",)


def record_benchmark_publication(
    state: FixingState,
    *,
    observation_id: str,
    published_at: datetime | UTCTimestamp,
    source_id: str,
    publication_date: date | None = None,
    evidence_reference: str | None = None,
) -> FixingActionResult:
    """Record the official benchmark publication timestamp for an observation."""
    if not isinstance(state, FixingState):
        raise TypeError("state must be a FixingState")
    target = state.get_observation(observation_id)
    if target is None:
        raise KeyError(f"Unknown observation_id {observation_id!r}")

    pub_ts = _utc_instant(published_at, "published_at")
    assert pub_ts is not None
    pub_day = publication_date if publication_date is not None else pub_ts.value.date()
    if type(pub_day) is not date:
        raise TypeError("publication_date must be an exact date")
    src = _text(source_id, "source_id")

    updated_obs = tuple(
        replace(o, published_at=pub_ts, publication_date=pub_day)
        if o.observation_id == observation_id
        else o
        for o in state.observations
    )
    new_state = replace(state, observations=updated_obs)

    obs = ObservedEvent(
        event_id=f"EVT:BENCH_PUB:{observation_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.BENCHMARK_PUBLICATION,
        status=LifecycleEventStatus.OCCURRED,
        occurred_at=pub_ts,
        published_at=pub_ts,
        source_id=src,
        evidence_reference=evidence_reference,
        payload={
            "fixing_event_kind": FixingEventKind.BENCHMARK_PUBLICATION.value,
            "observation_id": observation_id,
            "fixing_id": str(target.fixing_id),
            "benchmark_id": target.benchmark_id,
            "publication_date": pub_day.isoformat(),
        },
    )
    return FixingActionResult(state=new_state, event=obs.to_lifecycle_event())
