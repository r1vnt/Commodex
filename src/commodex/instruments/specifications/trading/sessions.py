"""Select named segments of a Calendar session."""

from dataclasses import dataclass

from ....core.calendar.sessions import SessionCalendar, get_session_intervals
from .._common import _members
from ..identifiers import _text


@dataclass(frozen=True, slots=True)
class TradingSessionReference:
    calendar_id: str
    segments: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "calendar_id", _text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "segments", _members(self.segments, _segment))

    def intervals(self, calendar: SessionCalendar, trade_date, *, permission="execution", as_of=None):
        if not isinstance(calendar, SessionCalendar) or calendar.calendar_id != self.calendar_id:
            raise ValueError("Expected the referenced Calendar session calendar")
        session = calendar.session_for_date(trade_date, as_of=as_of)
        if session is None:
            return ()
        intervals = get_session_intervals(session, permission=permission)
        return tuple(iv for iv in intervals if not self.segments or iv.segment in self.segments)


def _segment(value):
    return _text(value, "segment")
