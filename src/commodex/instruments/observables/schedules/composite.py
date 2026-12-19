"""Composite observation schedules combining multiple child schedules (Section 28)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from .base import BaseObservationSchedule
from .types import (
    CompositeCombineMode,
    MonitoringMode,
    ScheduleKind,
    ScheduledObservationItem,
    _freeze_meta,
)

__all__ = (
    "CompositeObservationSchedule",
    "compose_observation_schedules",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CompositeObservationSchedule(BaseObservationSchedule):
    """Immutable composite schedule combining multiple component schedules.

    Preserves ``requires_continuous_monitoring=True`` if ANY component schedule requires continuous monitoring.
    """

    schedule_id: str
    observable_reference: str
    components: tuple[BaseObservationSchedule, ...]
    combine_mode: CompositeCombineMode | str = CompositeCombineMode.UNION
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        comps = tuple(self.components)
        if not comps:
            raise ValueError("CompositeObservationSchedule requires at least one component schedule")
        for c in comps:
            if not isinstance(c, BaseObservationSchedule):
                raise TypeError("All components must be BaseObservationSchedule instances")
        object.__setattr__(self, "components", comps)
        object.__setattr__(
            self,
            "combine_mode",
            self.combine_mode if isinstance(self.combine_mode, CompositeCombineMode) else CompositeCombineMode(str(self.combine_mode).strip().lower()),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def schedule_kind(self) -> ScheduleKind:
        return ScheduleKind.COMPOSITE

    @property
    def monitoring_mode(self) -> MonitoringMode:
        if any(c.requires_continuous_monitoring for c in self.components):
            return MonitoringMode.CONTINUOUS
        if any(c.monitoring_mode is MonitoringMode.INTERVAL for c in self.components):
            return MonitoringMode.INTERVAL
        if all(c.monitoring_mode is MonitoringMode.EVENT_DRIVEN for c in self.components):
            return MonitoringMode.EVENT_DRIVEN
        return MonitoringMode.DISCRETE

    def to_scheduled_items(self) -> tuple[ScheduledObservationItem, ...]:
        if self.requires_continuous_monitoring:
            raise ValueError(
                f"CompositeObservationSchedule {self.schedule_id!r} contains a continuous-monitoring "
                "component and cannot be silently flattened into discrete items"
            )
        if self.combine_mode is CompositeCombineMode.INTERSECTION:
            sets = [
                {item.observation_key: item for item in comp.to_scheduled_items()}
                for comp in self.components
            ]
            common_keys = set(sets[0].keys())
            for mapping in sets[1:]:
                common_keys &= set(mapping.keys())
            items = [sets[0][k] for k in sets[0] if k in common_keys]
            return tuple(sorted(items, key=lambda x: x.observation_key.start))

        # UNION / SEQUENTIAL / LAYERED: preserve chronological order & deduplicate identical (observable, key) pairs
        seen: set[tuple[str, object]] = set()
        merged: list[ScheduledObservationItem] = []
        for comp in self.components:
            for item in comp.to_scheduled_items():
                sig = (item.observable_reference, item.observation_key)
                if sig not in seen:
                    seen.add(sig)
                    merged.append(item)
        # Sort only if all keys share the same temporal type
        if merged and len({type(m.observation_key.start) for m in merged}) == 1:
            merged.sort(key=lambda x: x.observation_key.start)
        return tuple(merged)


def compose_observation_schedules(
    schedule_id: str,
    *,
    observable_reference: str,
    components: Sequence[BaseObservationSchedule],
    combine_mode: CompositeCombineMode | str = CompositeCombineMode.UNION,
    **kwargs: Any,
) -> CompositeObservationSchedule:
    """Create an immutable :class:`CompositeObservationSchedule`."""
    return CompositeObservationSchedule(
        schedule_id=schedule_id,
        observable_reference=observable_reference,
        components=tuple(components),
        combine_mode=combine_mode,
        **kwargs,
    )
