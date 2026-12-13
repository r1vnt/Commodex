"""Batch portfolio-level lifecycle queries across multiple instruments (Section 23)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Generic, TypeVar

from ....core.calendar.types import UTCTimestamp
from ..base import BaseLifecycle
from ..enums import LifecycleEventType
from ..types import LifecycleEvent, TemporalPoint
from .dates import get_event_date_info
from .deadlines import (
    DeadlineQueryRecord,
    get_missed_deadlines,
    get_upcoming_deadlines,
    get_upcoming_events,
)
from .events import event_reference_point

__all__ = (
    "BatchQueryResult",
    "batch_query",
    "batch_upcoming_events",
    "batch_upcoming_deadlines",
    "batch_missed_deadlines",
    "batch_date_matrix",
)

T = TypeVar("T")


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchQueryResult(Generic[T]):
    """Per-instrument outcome of a batch lifecycle query."""

    instrument_id: str
    value: T | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def batch_query(
    lifecycles: Iterable[BaseLifecycle],
    query_fn: Callable[[BaseLifecycle], T],
    *,
    fail_fast: bool = False,
) -> tuple[BatchQueryResult[T], ...]:
    """Execute ``query_fn`` across a portfolio of lifecycles, capturing per-instrument errors unless ``fail_fast``."""
    results: list[BatchQueryResult[T]] = []
    for lc in lifecycles:
        if not isinstance(lc, BaseLifecycle):
            raise TypeError(f"Expected BaseLifecycle instances, got {type(lc).__name__}")
        try:
            val = query_fn(lc)
            results.append(BatchQueryResult(instrument_id=str(lc.instrument_id), value=val))
        except Exception as exc:
            if fail_fast:
                raise
            results.append(BatchQueryResult(instrument_id=str(lc.instrument_id), error=str(exc)))
    return tuple(results)


def _sort_key_event(ev: LifecycleEvent) -> tuple[date, str, str]:
    pt = event_reference_point(ev, prefer_occurred=False)
    day = pt if type(pt) is date else (pt.value.date() if pt is not None else date.max)
    return (day, str(ev.instrument_id), str(ev.event_id))


def batch_upcoming_events(
    lifecycles: Iterable[BaseLifecycle],
    *,
    as_of: date | datetime | UTCTimestamp,
    horizon: timedelta | None = None,
    event_types: Iterable[LifecycleEventType | str] | None = None,
) -> tuple[LifecycleEvent, ...]:
    """Merge upcoming active events across multiple instruments in deterministic chronological order."""
    merged: list[LifecycleEvent] = []
    type_list = tuple(event_types) if event_types is not None else None
    for lc in lifecycles:
        merged.extend(
            get_upcoming_events(lc, as_of=as_of, horizon=horizon, event_types=type_list)
        )
    merged.sort(key=_sort_key_event)
    return tuple(merged)


def batch_upcoming_deadlines(
    lifecycles: Iterable[BaseLifecycle],
    *,
    as_of: date | datetime | UTCTimestamp,
    horizon: timedelta | None = None,
) -> tuple[DeadlineQueryRecord, ...]:
    """Collect and sort upcoming contractual deadlines across a portfolio of instruments."""
    merged: list[DeadlineQueryRecord] = []
    for lc in lifecycles:
        merged.extend(get_upcoming_deadlines(lc, as_of=as_of, horizon=horizon))
    merged.sort(
        key=lambda r: (
            r.deadline.deadline_at
            if type(r.deadline.deadline_at) is date
            else r.deadline.deadline_at.value.date(),
            r.instrument_id,
            r.event_id,
        )
    )
    return tuple(merged)


def batch_missed_deadlines(
    lifecycles: Iterable[BaseLifecycle],
    *,
    as_of: date | datetime | UTCTimestamp,
) -> tuple[DeadlineQueryRecord, ...]:
    """Collect all missed active deadlines across a portfolio of instruments."""
    merged: list[DeadlineQueryRecord] = []
    for lc in lifecycles:
        merged.extend(get_missed_deadlines(lc, as_of=as_of))
    merged.sort(
        key=lambda r: (
            r.deadline.deadline_at
            if type(r.deadline.deadline_at) is date
            else r.deadline.deadline_at.value.date(),
            r.instrument_id,
            r.event_id,
        )
    )
    return tuple(merged)


def batch_date_matrix(
    lifecycles: Iterable[BaseLifecycle],
    *,
    event_types: Iterable[LifecycleEventType | str] = (
        LifecycleEventType.FIRST_TRADE,
        LifecycleEventType.FIRST_NOTICE,
        LifecycleEventType.LAST_TRADE,
        LifecycleEventType.EXPIRY,
        LifecycleEventType.FIRST_DELIVERY,
        LifecycleEventType.FINAL_SETTLEMENT,
    ),
) -> dict[str, dict[str, TemporalPoint | None]]:
    """Build an ``{instrument_id: {event_type: date_or_timestamp}}`` milestone matrix."""
    et_list = tuple(LifecycleEventType(t) for t in event_types)
    matrix: dict[str, dict[str, TemporalPoint | None]] = {}
    for lc in lifecycles:
        if not isinstance(lc, BaseLifecycle):
            raise TypeError(f"Expected BaseLifecycle instances, got {type(lc).__name__}")
        row: dict[str, TemporalPoint | None] = {}
        for et in et_list:
            row[et.value] = get_event_date_info(lc, et).value
        matrix[str(lc.instrument_id)] = row
    return matrix
