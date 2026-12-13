"""Physical delivery windows (single or multi-period eligible delivery intervals)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, _text
from ..enums import BoundaryPolicy, LifecycleWindowType
from ..types import LifecycleWindow, TemporalPoint, _opt_text, _temporal_point

__all__ = (
    "DeliveryWindowSpec",
    "get_delivery_window",
    "is_within_delivery_window",
)


@dataclass(frozen=True, slots=True)
class DeliveryWindowSpec:
    """Eligible physical delivery interval (date-only or timestamp precision)."""

    window_id: str
    instrument_id: InstrumentId
    start_at: TemporalPoint
    end_at: TemporalPoint
    delivery_location: str | None = None
    calendar_id: str | None = None
    timezone: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        st = _temporal_point(self.start_at, "start_at")
        en = _temporal_point(self.end_at, "end_at")
        if st is None or en is None or type(st) is not type(en) or st > en:
            raise ValueError("DeliveryWindowSpec requires valid matching-precision start_at <= end_at")
        object.__setattr__(self, "start_at", st)
        object.__setattr__(self, "end_at", en)
        object.__setattr__(self, "delivery_location", _opt_text(self.delivery_location, "delivery_location"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))


def get_delivery_window(spec: DeliveryWindowSpec) -> LifecycleWindow:
    return LifecycleWindow(
        window_id=spec.window_id,
        window_type=LifecycleWindowType.DELIVERY,
        start=spec.start_at,
        end=spec.end_at,
        start_boundary=BoundaryPolicy.INCLUSIVE,
        end_boundary=BoundaryPolicy.INCLUSIVE,
        calendar_id=spec.calendar_id,
        timezone=spec.timezone,
    )


def is_within_delivery_window(
    spec: DeliveryWindowSpec,
    reference_time: date | datetime | UTCTimestamp,
) -> bool:
    return get_delivery_window(spec).contains(reference_time)
