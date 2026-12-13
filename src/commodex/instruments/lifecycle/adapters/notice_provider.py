"""Dedicated notice provider adapters implementing NoticeProvider (Section 25.1)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..notices.types import NoticeRecord, NoticeType
from ..queries.events import _compare_points
from ..types import _temporal_point
from .base import BaseLifecycleAdapter, LifecycleProviderCategory

__all__ = (
    "InMemoryNoticeProvider",
    "CallbackNoticeProvider",
)


def _filter_notices(
    records: Iterable[NoticeRecord],
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
    notice_type: NoticeType | str | None = None,
) -> tuple[NoticeRecord, ...]:
    cutoff = _temporal_point(as_of, "as_of")
    target = NoticeType(notice_type) if notice_type is not None else None
    out: list[NoticeRecord] = []
    for rec in records:
        if target is not None and rec.notice_type is not target:
            continue
        if cutoff is not None:
            known = rec.recorded_at or rec.published_at or rec.notice_at
            if _compare_points(known, cutoff) > 0:
                continue
        out.append(rec)
    return tuple(out)


class InMemoryNoticeProvider(BaseLifecycleAdapter):
    """In-memory implementation of :class:`NoticeProvider`."""

    def __init__(
        self,
        provider_id: str = "notices.memory",
        *,
        notices: Iterable[NoticeRecord] = (),
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.CLEARING_HOUSE,
    ) -> None:
        super().__init__(provider_id, category=category)
        self._by_inst: dict[str, list[NoticeRecord]] = {}
        for n in notices:
            self.add_notice(n)

    def add_notice(self, notice: NoticeRecord) -> None:
        if not isinstance(notice, NoticeRecord):
            raise TypeError("notice must be a NoticeRecord")
        self._by_inst.setdefault(str(notice.instrument_id), []).append(notice)

    def get_notices(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
        notice_type: NoticeType | str | None = None,
    ) -> tuple[NoticeRecord, ...]:
        return _filter_notices(
            self._by_inst.get(str(instrument_id), ()),
            as_of=as_of,
            notice_type=notice_type,
        )


class CallbackNoticeProvider(BaseLifecycleAdapter):
    """Adapts an external notice feed callable into a :class:`NoticeProvider`."""

    def __init__(
        self,
        provider_id: str,
        fetch_fn: Callable[[str], Iterable[NoticeRecord]],
        *,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.CUSTOM,
    ) -> None:
        super().__init__(provider_id, category=category)
        if not callable(fetch_fn):
            raise TypeError("fetch_fn must be callable")
        self._fetch_fn = fetch_fn

    def get_notices(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NoticeRecord, ...]:
        return _filter_notices(self._fetch_fn(str(instrument_id)), as_of=as_of)
