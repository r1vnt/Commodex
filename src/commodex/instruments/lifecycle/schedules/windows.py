"""Construction of lifecycle activity windows (trading, notice, delivery, fixing, exercise)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..enums import BoundaryPolicy, LifecycleEventType, LifecycleWindowType
from ..types import LifecycleEvent, LifecycleWindow, _opt_text

__all__ = (
    "WindowRule",
    "build_schedule_windows",
)


@dataclass(frozen=True, slots=True)
class WindowRule:
    """Declarative rule constructing a :class:`LifecycleWindow` between two scheduled events."""

    window_id: str
    window_type: LifecycleWindowType
    start_event_type: LifecycleEventType
    end_event_type: LifecycleEventType
    start_boundary: BoundaryPolicy = BoundaryPolicy.INCLUSIVE
    end_boundary: BoundaryPolicy = BoundaryPolicy.INCLUSIVE
    calendar_id: str | None = None
    timezone: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_id", _text(self.window_id, "window_id"))
        object.__setattr__(self, "window_type", LifecycleWindowType(self.window_type))
        object.__setattr__(self, "start_event_type", LifecycleEventType(self.start_event_type))
        object.__setattr__(self, "end_event_type", LifecycleEventType(self.end_event_type))
        object.__setattr__(self, "start_boundary", BoundaryPolicy(self.start_boundary))
        object.__setattr__(self, "end_boundary", BoundaryPolicy(self.end_boundary))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))


def build_schedule_windows(
    events: Iterable[LifecycleEvent],
    rules: Iterable[WindowRule],
) -> tuple[LifecycleWindow, ...]:
    """Derive :class:`LifecycleWindow` intervals from generated schedule events."""
    by_type: dict[LifecycleEventType, list[LifecycleEvent]] = {}
    for ev in events:
        if isinstance(ev.event_type, LifecycleEventType):
            by_type.setdefault(ev.event_type, []).append(ev)

    windows: list[LifecycleWindow] = []
    for rule in rules:
        starts = by_type.get(rule.start_event_type)
        ends = by_type.get(rule.end_event_type)
        if not starts or not ends:
            continue
        start_pt = starts[0].primary_time
        end_pt = ends[-1].primary_time
        if start_pt is None or end_pt is None:
            continue
        windows.append(
            LifecycleWindow(
                window_id=rule.window_id,
                window_type=rule.window_type,
                start=start_pt,
                end=end_pt,
                start_boundary=rule.start_boundary,
                end_boundary=rule.end_boundary,
                calendar_id=rule.calendar_id,
                timezone=rule.timezone,
                description=rule.description,
            )
        )
    return tuple(windows)
