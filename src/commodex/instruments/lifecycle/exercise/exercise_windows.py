"""Option exercise window specifications, deadlines, and openness checks (Section 13.2)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, _text
from ..enums import (
    BoundaryPolicy,
    CutoffType,
    LifecycleEventStatus,
    LifecycleEventType,
    LifecycleWindowType,
)
from ..types import (
    LifecycleDeadline,
    LifecycleEvent,
    LifecycleWindow,
    TemporalPoint,
    _opt_text,
    _temporal_point,
    _validate_timezone,
)
from .types import (
    ExerciseActionResult,
    ExerciseState,
    ExerciseStyleConvention,
    OptionLifecycleStatus,
)

__all__ = (
    "ExerciseWindowSpec",
    "get_exercise_window",
    "get_exercise_deadline",
    "is_exercise_window_open",
    "open_exercise_window",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseWindowSpec:
    """Contractual specification of an option exercise eligibility window and cutoff."""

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
        if st is None or en is None or type(st) is not type(en) or st > en:
            raise ValueError("ExerciseWindowSpec requires matching-precision start_at <= end_at")
        object.__setattr__(self, "start_at", st)
        object.__setattr__(self, "end_at", en)
        if self.cutoff_time is not None and (
            type(self.cutoff_time) is not time or self.cutoff_time.tzinfo is not None
        ):
            raise ValueError("cutoff_time must be a naive wall-clock time")
        object.__setattr__(self, "timezone", _validate_timezone(self.timezone))
        if self.cutoff_time is not None and self.timezone is None:
            raise ValueError("cutoff_time requires an explicit IANA timezone")
        object.__setattr__(self, "cutoff_type", CutoffType(self.cutoff_type))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.grace_period is not None and (
            not isinstance(self.grace_period, timedelta) or self.grace_period < timedelta(0)
        ):
            raise ValueError("grace_period must be a non-negative timedelta")


def _combine_cutoff(target_date: date, cutoff_time: time, tz_name: str) -> UTCTimestamp:
    dt = datetime(
        target_date.year,
        target_date.month,
        target_date.day,
        cutoff_time.hour,
        cutoff_time.minute,
        cutoff_time.second,
        cutoff_time.microsecond,
        tzinfo=ZoneInfo(tz_name),
    )
    return UTCTimestamp(dt)


def get_exercise_window(
    spec_or_convention: ExerciseWindowSpec | ExerciseStyleConvention,
    *,
    window_id: str | None = None,
) -> LifecycleWindow:
    """Build a :class:`LifecycleWindow` from an :class:`ExerciseWindowSpec` or Core convention."""
    if isinstance(spec_or_convention, ExerciseWindowSpec):
        spec = spec_or_convention
        return LifecycleWindow(
            window_id=spec.window_id,
            window_type=LifecycleWindowType.EXERCISE,
            start=spec.start_at,
            end=spec.end_at,
            start_boundary=BoundaryPolicy.INCLUSIVE,
            end_boundary=BoundaryPolicy.INCLUSIVE,
            timezone=spec.timezone,
            calendar_id=spec.calendar_id,
            description=spec.description,
        )
    if isinstance(spec_or_convention, ExerciseStyleConvention):
        conv = spec_or_convention
        if conv.exercise_window is not None and (
            conv.exercise_window.start_date is not None
            and conv.exercise_window.end_date is not None
        ):
            start_d = conv.exercise_window.start_date
            end_d = conv.exercise_window.end_date
        elif conv.exercise_dates:
            start_d = conv.exercise_dates[0]
            end_d = conv.exercise_dates[-1]
        else:
            raise ValueError(
                "ExerciseStyleConvention has neither bounded exercise_window nor exercise_dates"
            )
        return LifecycleWindow(
            window_id=window_id or f"EXWIN:{conv.style.value}",
            window_type=LifecycleWindowType.EXERCISE,
            start=start_d,
            end=end_d,
            start_boundary=BoundaryPolicy.INCLUSIVE,
            end_boundary=BoundaryPolicy.INCLUSIVE,
            timezone=conv.timezone,
            calendar_id=conv.calendar_id,
        )
    raise TypeError("Expected ExerciseWindowSpec or ExerciseStyleConvention")


def get_exercise_deadline(
    spec_or_convention: ExerciseWindowSpec | ExerciseStyleConvention,
    *,
    exercise_date: date | None = None,
) -> LifecycleDeadline:
    """Resolve the exercise instruction cutoff :class:`LifecycleDeadline`."""
    if isinstance(spec_or_convention, ExerciseWindowSpec):
        spec = spec_or_convention
        if spec.cutoff_time is not None:
            assert spec.timezone is not None
            end_day = spec.end_at if type(spec.end_at) is date else spec.end_at.value.date()
            dl_pt: TemporalPoint = _combine_cutoff(end_day, spec.cutoff_time, spec.timezone)
            cutoff = (
                spec.cutoff_type
                if spec.cutoff_type is not CutoffType.DATE_ONLY
                else CutoffType.FIXED_LOCAL_TIME
            )
        else:
            dl_pt = spec.end_at
            cutoff = spec.cutoff_type
        return LifecycleDeadline(
            deadline_id=f"DL:{spec.window_id}",
            deadline_at=dl_pt,
            cutoff_type=cutoff,
            timezone=spec.timezone,
            calendar_id=spec.calendar_id,
            grace_period=spec.grace_period,
            description=spec.description or "Option exercise cutoff",
        )

    if isinstance(spec_or_convention, ExerciseStyleConvention):
        conv = spec_or_convention
        target_day = exercise_date
        if target_day is None:
            if conv.exercise_dates:
                target_day = conv.exercise_dates[-1]
            elif conv.exercise_window is not None and conv.exercise_window.end_date is not None:
                target_day = conv.exercise_window.end_date
            else:
                raise ValueError("exercise_date is required when convention has no end/expiry date")
        if type(target_day) is not date:
            raise TypeError("exercise_date must be an exact date")
        cutoff_t = conv.cutoff_time or (
            conv.exercise_window.cutoff_time if conv.exercise_window else None
        )
        tz_name = conv.timezone or (conv.exercise_window.timezone if conv.exercise_window else None)
        if cutoff_t is not None:
            if tz_name is None:
                raise ValueError("Exercise cutoff_time requires an explicit IANA timezone")
            dl_pt = _combine_cutoff(target_day, cutoff_t, tz_name)
            cutoff = CutoffType.FIXED_LOCAL_TIME
        else:
            dl_pt = target_day
            cutoff = CutoffType.DATE_ONLY
        return LifecycleDeadline(
            deadline_id=f"DL:EX:{target_day.isoformat()}",
            deadline_at=dl_pt,
            cutoff_type=cutoff,
            timezone=tz_name,
            calendar_id=conv.calendar_id,
            description="Contractual option exercise cutoff",
        )

    raise TypeError("Expected ExerciseWindowSpec or ExerciseStyleConvention")


def is_exercise_window_open(
    spec_or_convention: ExerciseWindowSpec | ExerciseStyleConvention,
    reference_time: date | datetime | UTCTimestamp,
) -> bool:
    """Return True if ``reference_time`` lies within the permitted exercise window and cutoff."""
    ref = _temporal_point(reference_time, "reference_time")
    assert ref is not None

    if isinstance(spec_or_convention, ExerciseWindowSpec):
        spec = spec_or_convention
        win = get_exercise_window(spec)
        if type(ref) is type(spec.start_at):
            in_win = win.contains(ref)
        else:
            ref_day = ref if type(ref) is date else ref.value.date()
            start_day = spec.start_at if type(spec.start_at) is date else spec.start_at.value.date()
            end_day = spec.end_at if type(spec.end_at) is date else spec.end_at.value.date()
            in_win = start_day <= ref_day <= end_day
        if not in_win:
            return False
        dl = get_exercise_deadline(spec)
        if type(ref) is type(dl.deadline_at):
            return not dl.is_past(ref)
        return True

    if isinstance(spec_or_convention, ExerciseStyleConvention):
        conv = spec_or_convention
        ref_day = ref if type(ref) is date else ref.value.date()
        if not conv.is_eligible_exercise_date(ref_day):
            return False
        cutoff_t = conv.cutoff_time or (
            conv.exercise_window.cutoff_time if conv.exercise_window else None
        )
        tz_name = conv.timezone or (conv.exercise_window.timezone if conv.exercise_window else None)
        if cutoff_t is not None and tz_name is not None and isinstance(ref, UTCTimestamp):
            dl = get_exercise_deadline(conv, exercise_date=ref_day)
            return not dl.is_past(ref)
        return True

    raise TypeError("Expected ExerciseWindowSpec or ExerciseStyleConvention")


def open_exercise_window(
    state: ExerciseState,
    spec: ExerciseWindowSpec,
    *,
    opened_at: date | datetime | UTCTimestamp | None = None,
) -> ExerciseActionResult:
    """Transition an active option into ``EXERCISE_ELIGIBLE`` and emit ``EXERCISE_WINDOW_OPEN``."""
    if not isinstance(state, ExerciseState):
        raise TypeError("state must be an ExerciseState")
    if not isinstance(spec, ExerciseWindowSpec):
        raise TypeError("spec must be an ExerciseWindowSpec")
    if state.status not in {OptionLifecycleStatus.ACTIVE, OptionLifecycleStatus.EXERCISE_ELIGIBLE}:
        raise ValueError(f"Cannot open exercise window from status {state.status.value!r}")

    at = _temporal_point(opened_at, "opened_at") if opened_at is not None else spec.start_at
    ev_status = (
        LifecycleEventStatus.OCCURRED if opened_at is not None else LifecycleEventStatus.SCHEDULED
    )
    new_state = replace(state, status=OptionLifecycleStatus.EXERCISE_ELIGIBLE)
    ev = LifecycleEvent(
        event_id=f"EVT:EX_WIN_OPEN:{spec.window_id}",
        instrument_id=state.instrument_id,
        event_type=LifecycleEventType.EXERCISE_WINDOW_OPEN,
        status=ev_status,
        scheduled_at=spec.start_at,
        occurred_at=at if opened_at is not None else None,
        calendar_id=spec.calendar_id,
        payload={
            "window_id": spec.window_id,
            "style": state.style_convention.style.value,
        },
    )
    return ExerciseActionResult(state=new_state, event=ev)
