"""Expiration window representation (e.g., option expiry/exercise window or barrier observation window)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, _text
from ..enums import BoundaryPolicy, LifecycleWindowType
from ..types import LifecycleWindow, TemporalPoint, _opt_text, _temporal_point

__all__ = (
    "ExpirationWindowSpec",
    "get_expiration_window",
    "is_in_expiration_window",
)


@dataclass(frozen=True, slots=True)
class ExpirationWindowSpec:
    """Permitted interval during which expiration or expiry-day actions take place."""

    window_id: str
    instrument_id: InstrumentId
    start_at: TemporalPoint
    end_at: TemporalPoint
    calendar_id: str | None = None
    timezone: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        st = _temporal_point(self.start_at, "start_at")
        en = _temporal_point(self.end_at, "end_at")
        if st is None or en is None:
            raise ValueError("start_at and end_at are required")
        if type(st) is not type(en):
            raise TypeError("start_at and end_at must share precision")
        if st > en:
            raise ValueError("start_at cannot follow end_at")
        object.__setattr__(self, "start_at", st)
        object.__setattr__(self, "end_at", en)
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))


def get_expiration_window(spec: ExpirationWindowSpec) -> LifecycleWindow:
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


def is_in_expiration_window(
    spec: ExpirationWindowSpec,
    reference_time: date | datetime | UTCTimestamp,
) -> bool:
    return get_expiration_window(spec).contains(reference_time)
