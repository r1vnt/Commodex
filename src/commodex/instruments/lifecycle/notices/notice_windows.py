"""Notice window construction, openness checks, and cutoff deadline resolution (Section 8.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, _text
from ..enums import BoundaryPolicy, CutoffType, LifecycleWindowType
from ..types import (
    LifecycleDeadline,
    LifecycleWindow,
    TemporalPoint,
    _opt_text,
    _temporal_point,
    _validate_timezone,
)

__all__ = (
    "NoticeWindowSpec",
    "get_notice_window",
    "is_notice_window_open",
    "get_notice_deadline",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class NoticeWindowSpec:
    """Contractual specification of a notice eligibility window and cutoff deadline."""

    window_id: str
    instrument_id: InstrumentId
    start_at: TemporalPoint
    end_at: TemporalPoint
    cutoff_time: time | None = None
    timezone: str | None = None
    cutoff_type: CutoffType = CutoffType.DATE_ONLY
    calendar_id: str | None = None
    grace_period: timedelta | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        st = _temporal_point(self.start_at, "start_at")
        en = _temporal_point(self.end_at, "end_at")
        if st is None or en is None:
            raise ValueError("start_at and end_at are required")
        if type(st) is not type(en):
            raise TypeError("start_at and end_at must share the same precision (both date or both timestamp)")
        if st > en:
            raise ValueError("Notice window start_at cannot follow end_at")
        object.__setattr__(self, "start_at", st)
        object.__setattr__(self, "end_at", en)
        if self.cutoff_time is not None and (type(self.cutoff_time) is not time or self.cutoff_time.tzinfo is not None):
            raise ValueError("cutoff_time must be a naive wall-clock time")
        object.__setattr__(self, "timezone", _validate_timezone(self.timezone))
        if self.cutoff_time is not None and self.timezone is None:
            raise ValueError("cutoff_time requires an explicit IANA timezone")
        object.__setattr__(self, "cutoff_type", CutoffType(self.cutoff_type))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))


def get_notice_window(spec: NoticeWindowSpec) -> LifecycleWindow:
    """Return the :class:`LifecycleWindow` representing ``spec``."""
    if not isinstance(spec, NoticeWindowSpec):
        raise TypeError("spec must be a NoticeWindowSpec")
    return LifecycleWindow(
        window_id=spec.window_id,
        window_type=LifecycleWindowType.NOTICE,
        start=spec.start_at,
        end=spec.end_at,
        start_boundary=BoundaryPolicy.INCLUSIVE,
        end_boundary=BoundaryPolicy.INCLUSIVE,
        timezone=spec.timezone,
        calendar_id=spec.calendar_id,
        description=spec.description,
    )


def get_notice_deadline(spec: NoticeWindowSpec) -> LifecycleDeadline:
    """Resolve the final :class:`LifecycleDeadline` for ``spec`` (retaining date-only precision if no cutoff_time)."""
    if not isinstance(spec, NoticeWindowSpec):
        raise TypeError("spec must be a NoticeWindowSpec")
    if spec.cutoff_time is not None:
        assert spec.timezone is not None
        end_day = spec.end_at if type(spec.end_at) is date else spec.end_at.value.date()
        local_dt = datetime(
            end_day.year,
            end_day.month,
            end_day.day,
            spec.cutoff_time.hour,
            spec.cutoff_time.minute,
            spec.cutoff_time.second,
            spec.cutoff_time.microsecond,
            tzinfo=ZoneInfo(spec.timezone),
        )
        deadline_pt: TemporalPoint = UTCTimestamp(local_dt)
        cutoff = spec.cutoff_type if spec.cutoff_type is not CutoffType.DATE_ONLY else CutoffType.FIXED_LOCAL_TIME
    else:
        deadline_pt = spec.end_at
        cutoff = spec.cutoff_type

    return LifecycleDeadline(
        deadline_id=f"DL:{spec.window_id}",
        deadline_at=deadline_pt,
        cutoff_type=cutoff,
        timezone=spec.timezone,
        calendar_id=spec.calendar_id,
        grace_period=spec.grace_period,
        description=spec.description or "Final notice submission cutoff",
    )


def is_notice_window_open(
    spec: NoticeWindowSpec,
    reference_time: date | datetime | UTCTimestamp,
) -> bool:
    """Return True if ``reference_time`` lies within the notice window and before/at its deadline."""
    ref = _temporal_point(reference_time, "reference_time")
    assert ref is not None
    win = get_notice_window(spec)

    if type(ref) is type(spec.start_at):
        in_win = win.contains(ref)
    else:
        # Cross-precision check against civil dates first
        ref_day = ref if type(ref) is date else ref.value.date()
        start_day = spec.start_at if type(spec.start_at) is date else spec.start_at.value.date()
        end_day = spec.end_at if type(spec.end_at) is date else spec.end_at.value.date()
        in_win = start_day <= ref_day <= end_day

    if not in_win:
        return False

    dl = get_notice_deadline(spec)
    if type(ref) is type(dl.deadline_at):
        return not dl.is_past(ref)
    return True
