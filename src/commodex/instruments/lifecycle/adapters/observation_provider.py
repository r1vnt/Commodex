"""Dedicated benchmark fixing observation providers implementing FixingEventProvider (Section 25.1)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..fixing.types import ObservedFixingRecord
from ..queries.events import _compare_points
from ..types import _temporal_point
from .base import BaseLifecycleAdapter, LifecycleProviderCategory

__all__ = (
    "InMemoryFixingProvider",
    "CallbackFixingProvider",
)


def _filter_fixings(
    records: Iterable[ObservedFixingRecord],
    *,
    start: date | datetime | UTCTimestamp | None = None,
    end: date | datetime | UTCTimestamp | None = None,
    as_of: date | datetime | UTCTimestamp | None = None,
    benchmark_id: str | None = None,
) -> tuple[ObservedFixingRecord, ...]:
    st = _temporal_point(start, "start")
    en = _temporal_point(end, "end")
    cutoff = _temporal_point(as_of, "as_of")
    out: list[ObservedFixingRecord] = []
    for rec in records:
        if benchmark_id is not None and rec.benchmark_id != benchmark_id:
            continue
        if cutoff is not None:
            known = rec.published_at or rec.received_at
            if _compare_points(known, cutoff) > 0:
                continue
        if st is not None and _compare_points(rec.fixing_date, st) < 0:
            continue
        if en is not None and _compare_points(rec.fixing_date, en) > 0:
            continue
        out.append(rec)
    return tuple(out)


class InMemoryFixingProvider(BaseLifecycleAdapter):
    """Point-in-time in-memory implementation of :class:`FixingEventProvider`."""

    def __init__(
        self,
        provider_id: str = "fixings.memory",
        *,
        fixings: Iterable[ObservedFixingRecord] = (),
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.PRA,
    ) -> None:
        super().__init__(provider_id, category=category)
        self._by_inst: dict[str, list[ObservedFixingRecord]] = {}
        for fx in fixings:
            self.add_fixing(fx)

    def add_fixing(self, fixing: ObservedFixingRecord) -> None:
        if not isinstance(fixing, ObservedFixingRecord):
            raise TypeError("fixing must be an ObservedFixingRecord")
        self._by_inst.setdefault(str(fixing.instrument_id), []).append(fixing)

    def get_fixings(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
        benchmark_id: str | None = None,
    ) -> tuple[ObservedFixingRecord, ...]:
        return _filter_fixings(
            self._by_inst.get(str(instrument_id), ()),
            start=start,
            end=end,
            as_of=as_of,
            benchmark_id=benchmark_id,
        )


class CallbackFixingProvider(BaseLifecycleAdapter):
    """Adapts a PRA or market-data fixing feed callable into a :class:`FixingEventProvider`."""

    def __init__(
        self,
        provider_id: str,
        fetch_fn: Callable[[str], Iterable[ObservedFixingRecord]],
        *,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.PRA,
    ) -> None:
        super().__init__(provider_id, category=category)
        if not callable(fetch_fn):
            raise TypeError("fetch_fn must be callable")
        self._fetch_fn = fetch_fn

    def get_fixings(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ObservedFixingRecord, ...]:
        return _filter_fixings(
            self._fetch_fn(str(instrument_id)),
            start=start,
            end=end,
            as_of=as_of,
        )
