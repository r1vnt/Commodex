"""Nomination and renomination window specifications and opening events (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.delivery import DeliveryNominationConvention
from ...specifications.identifiers import InstrumentId, _text
from ..enums import (
    BoundaryPolicy,
    CutoffType,
    LifecycleEventStatus,
    LifecycleEventType,
    LifecycleTriggerType,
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
from .types import NominationEventKind

__all__ = (
    "NominationWindowSpec",
    "get_nomination_window",
    "is_nomination_window_open",
    "open_nomination_window",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class NominationWindowSpec:
    """Contractual specification of an eligible nomination or renomination window."""

    window_id: str
    instrument_id: InstrumentId
    start_at: TemporalPoint
    end_at: TemporalPoint
    is_renomination: bool = False
    cutoff_time: time | None = None
    timezone: str | None = None
    cutoff_type: CutoffType = CutoffType.DATE_ONLY
    calendar_id: str | None = None
    delivery_point: str | None = None
    grace_period: timedelta | None = None
    convention: DeliveryNominationConvention | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        st = _temporal_point(self.start_at, "start_at")
        en = _temporal_point(self.end_at, "end_at")
        if st is None or en is None:
            raise ValueError("start_at and end_at are required")
        if type(st) is not type(en):
            raise TypeError(
                "start_at and end_at must share the same precision (both date or both timestamp)"
            )
        if st > en:
            raise ValueError("Nomination window start_at cannot follow end_at")
        object.__setattr__(self, "start_at", st)
        object.__setattr__(self, "end_at", en)
        if type(self.is_renomination) is not bool:
            raise TypeError("is_renomination must be a bool")
        if self.convention is not None and not isinstance(
            self.convention, DeliveryNominationConvention
        ):
            raise TypeError("convention must be a DeliveryNominationConvention")

        eff_cutoff = self.cutoff_time
        eff_tz = self.timezone
        eff_cal = self.calendar_id
        if self.convention is not None:
            if eff_cutoff is None and self.convention.cutoff_time is not None:
                eff_cutoff = self.convention.cutoff_time
            if eff_tz is None and self.convention.timezone is not None:
                eff_tz = self.convention.timezone
            if eff_cal is None and self.convention.calendar_id is not None:
                eff_cal = self.convention.calendar_id

        if eff_cutoff is not None and (
            type(eff_cutoff) is not time or eff_cutoff.tzinfo is not None
        ):
            raise ValueError("cutoff_time must be a naive wall-clock time")
        object.__setattr__(self, "cutoff_time", eff_cutoff)
        object.__setattr__(self, "timezone", _validate_timezone(eff_tz))
        if eff_cutoff is not None and self.timezone is None:
            raise ValueError("cutoff_time requires an explicit IANA timezone")
        object.__setattr__(self, "cutoff_type", CutoffType(self.cutoff_type))
        object.__setattr__(self, "calendar_id", _opt_text(eff_cal, "calendar_id"))
        object.__setattr__(
            self, "delivery_point", _opt_text(self.delivery_point, "delivery_point")
        )
        if self.grace_period is not None:
            if not isinstance(self.grace_period, timedelta):
                raise TypeError("grace_period must be a timedelta")
            if self.grace_period < timedelta(0):
                raise ValueError("grace_period cannot be negative")


def get_nomination_window(spec: NominationWindowSpec) -> LifecycleWindow:
    """Build the :class:`LifecycleWindow` corresponding to ``spec``."""
    if not isinstance(spec, NominationWindowSpec):
        raise TypeError("spec must be a NominationWindowSpec")
    win_type = (
        LifecycleWindowType.RENOMINATION
        if spec.is_renomination
        else LifecycleWindowType.NOMINATION
    )
    return LifecycleWindow(
        window_id=spec.window_id,
        window_type=win_type,
        start=spec.start_at,
        end=spec.end_at,
        start_boundary=BoundaryPolicy.INCLUSIVE,
        end_boundary=BoundaryPolicy.INCLUSIVE,
        timezone=spec.timezone,
        calendar_id=spec.calendar_id,
        description=spec.description,
    )


def _window_deadline(spec: NominationWindowSpec) -> LifecycleDeadline:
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
        cutoff = (
            spec.cutoff_type
            if spec.cutoff_type is not CutoffType.DATE_ONLY
            else CutoffType.FIXED_LOCAL_TIME
        )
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
        description=spec.description or "Nomination window cutoff",
    )


def is_nomination_window_open(
    spec: NominationWindowSpec,
    reference_time: date | datetime | UTCTimestamp,
) -> bool:
    """Return True if ``reference_time`` lies within the nomination window and before its cutoff."""
    if not isinstance(spec, NominationWindowSpec):
        raise TypeError("spec must be a NominationWindowSpec")
    ref = _temporal_point(reference_time, "reference_time")
    assert ref is not None
    win = get_nomination_window(spec)

    if type(ref) is type(spec.start_at):
        in_win = win.contains(ref)
    else:
        ref_day = ref if type(ref) is date else ref.value.date()
        start_day = spec.start_at if type(spec.start_at) is date else spec.start_at.value.date()
        end_day = spec.end_at if type(spec.end_at) is date else spec.end_at.value.date()
        in_win = start_day <= ref_day <= end_day

    if not in_win:
        return False

    dl = _window_deadline(spec)
    if type(ref) is type(dl.deadline_at):
        return not dl.is_past(ref)
    return True


def open_nomination_window(
    spec: NominationWindowSpec,
    *,
    opened_at: date | datetime | UTCTimestamp | None = None,
    event_id: str | None = None,
) -> LifecycleEvent:
    """Create the ``NOMINATION_OPEN`` lifecycle event signalling submission eligibility."""
    if not isinstance(spec, NominationWindowSpec):
        raise TypeError("spec must be a NominationWindowSpec")
    at = _temporal_point(opened_at, "opened_at") if opened_at is not None else spec.start_at
    status = LifecycleEventStatus.OCCURRED if opened_at is not None else LifecycleEventStatus.SCHEDULED
    return LifecycleEvent(
        event_id=event_id or f"EVT:NOM_OPEN:{spec.window_id}",
        instrument_id=spec.instrument_id,
        event_type=LifecycleEventType.NOMINATION_OPEN,
        status=status,
        scheduled_at=spec.start_at,
        occurred_at=at if opened_at is not None else None,
        calendar_id=spec.calendar_id,
        payload={
            "nomination_event_kind": NominationEventKind.NOMINATION_WINDOW_OPEN.value,
            "trigger_type": (
                LifecycleTriggerType.DATE_BASED
                if type(spec.start_at) is date
                else LifecycleTriggerType.TIME_BASED
            ).value,
            "window_id": spec.window_id,
            "is_renomination": spec.is_renomination,
            "delivery_point": spec.delivery_point,
        },
    )
