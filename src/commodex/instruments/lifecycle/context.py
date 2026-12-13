"""Specialised immutable lifecycle contexts for generation, resolution, processing, history, scenarios, and reconciliation.

All contexts inherit from :class:`~commodex.instruments.lifecycle.types.LifecycleContext`
so downstream components can accept either the base context or a purpose-specific
context enforcing stronger invariants (such as mandatory ``as_of`` on historical
reconstruction or mandatory isolation on scenario simulation).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ..specifications.identifiers import VenueId, _text
from .enums import LifecycleEventType
from .types import (
    LifecycleContext,
    LifecycleEvent,
    _freeze_mapping,
    _opt_text,
)

__all__ = (
    "HistoricalKnowledgeBasis",
    "LifecycleContext",
    "LifecycleGenerationContext",
    "LifecycleResolutionContext",
    "LifecycleProcessingContext",
    "LifecycleHistoricalContext",
    "LifecycleScenarioContext",
    "LifecycleReconciliationContext",
)


class HistoricalKnowledgeBasis(StrEnum):
    """Visibility filter applied when reconstructing historical lifecycle state."""

    POINT_IN_TIME = "point_in_time"
    PUBLISHED_ONLY = "published_only"
    RECORDED_ONLY = "recorded_only"


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleGenerationContext(LifecycleContext):
    """Context governing creation of an expected lifecycle event schedule."""

    include_projected: bool = True
    include_optional_events: bool = False
    horizon_start: date | None = None
    horizon_end: date | None = None
    generation_policy: str = "strict"

    def __post_init__(self) -> None:
        super().__post_init__()
        for attr in ("include_projected", "include_optional_events"):
            if type(getattr(self, attr)) is not bool:
                raise TypeError(f"{attr} must be a bool")
        if self.horizon_start is not None and type(self.horizon_start) is not date:
            raise TypeError("horizon_start must be an exact civil date")
        if self.horizon_end is not None and type(self.horizon_end) is not date:
            raise TypeError("horizon_end must be an exact civil date")
        if self.horizon_start is not None and self.horizon_end is not None and self.horizon_start > self.horizon_end:
            raise ValueError("horizon_start cannot follow horizon_end")
        object.__setattr__(self, "generation_policy", _text(self.generation_policy, "generation_policy"))


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleResolutionContext(LifecycleContext):
    """Context governing resolution of applicable lifecycle rules, calendars, and references."""

    venue_id: VenueId | None = None
    jurisdiction: str | None = None
    provider_id: str | None = None
    allow_fallbacks: bool = False
    allow_synthetic: bool = False
    pinned_rule_versions: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", VenueId(self.venue_id))
        object.__setattr__(self, "jurisdiction", _opt_text(self.jurisdiction, "jurisdiction"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        for attr in ("allow_fallbacks", "allow_synthetic"):
            if type(getattr(self, attr)) is not bool:
                raise TypeError(f"{attr} must be a bool")
        if not isinstance(self.pinned_rule_versions, Mapping):
            raise TypeError("pinned_rule_versions must be a mapping")
        object.__setattr__(
            self,
            "pinned_rule_versions",
            MappingProxyType(
                {
                    _text(str(k), "rule_id"): _text(str(v), "rule_version")
                    for k, v in sorted(self.pinned_rule_versions.items())
                }
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleProcessingContext(LifecycleContext):
    """Context governing deterministic processing of supplied event occurrences."""

    allow_out_of_order: bool = False
    allow_partial: bool = True
    strict_dependencies: bool = True
    actor_id: str | None = None
    idempotency_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.processing_time is None:
            raise ValueError("LifecycleProcessingContext requires an explicit timezone-aware processing_time")
        for attr in ("allow_out_of_order", "allow_partial", "strict_dependencies"):
            if type(getattr(self, attr)) is not bool:
                raise TypeError(f"{attr} must be a bool")
        object.__setattr__(self, "actor_id", _opt_text(self.actor_id, "actor_id"))
        object.__setattr__(self, "idempotency_key", _opt_text(self.idempotency_key, "idempotency_key"))


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleHistoricalContext(LifecycleContext):
    """Context governing point-in-time historical lifecycle state reconstruction.

    Requires an explicit ``as_of`` UTC instant to prevent look-ahead bias.
    """

    knowledge_basis: HistoricalKnowledgeBasis | str = HistoricalKnowledgeBasis.POINT_IN_TIME
    exclude_unpublished: bool = True
    snapshot_id: str | None = None
    strict_historical: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.as_of is None:
            raise ValueError("LifecycleHistoricalContext requires an explicit timezone-aware as_of timestamp")
        object.__setattr__(self, "knowledge_basis", HistoricalKnowledgeBasis(self.knowledge_basis))
        for attr in ("exclude_unpublished", "strict_historical"):
            if type(getattr(self, attr)) is not bool:
                raise TypeError(f"{attr} must be a bool")
        object.__setattr__(self, "snapshot_id", _opt_text(self.snapshot_id, "snapshot_id"))


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleScenarioContext(LifecycleContext):
    """Isolated context for simulating hypothetical lifecycle events without mutating live state."""

    scenario_id: str
    scenario_name: str = ""
    base_snapshot_id: str | None = None
    hypothetical_events: tuple[LifecycleEvent, ...] = ()
    event_overrides: Mapping[str, object] = field(default_factory=dict)
    isolated: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "scenario_id", _text(self.scenario_id, "scenario_id"))
        if not isinstance(self.scenario_name, str):
            raise TypeError("scenario_name must be a string")
        object.__setattr__(self, "base_snapshot_id", _opt_text(self.base_snapshot_id, "base_snapshot_id"))
        ev_tuple = tuple(self.hypothetical_events)
        if any(not isinstance(e, LifecycleEvent) for e in ev_tuple):
            raise TypeError("hypothetical_events must contain LifecycleEvent instances")
        object.__setattr__(self, "hypothetical_events", ev_tuple)
        object.__setattr__(self, "event_overrides", _freeze_mapping(self.event_overrides, "event_overrides"))
        if self.isolated is not True:
            raise ValueError("LifecycleScenarioContext must remain isolated=True to protect live lifecycles")


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleReconciliationContext(LifecycleContext):
    """Context governing comparison of scheduled vs. observed lifecycle events."""

    reconciliation_id: str
    scheduled_source_id: str | None = None
    observed_source_id: str | None = None
    date_tolerance_days: int = 0
    time_tolerance: timedelta = timedelta(0)
    ignore_event_types: frozenset[LifecycleEventType] = frozenset()
    flag_missing_observed: bool = True
    flag_unexpected_observed: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "reconciliation_id", _text(self.reconciliation_id, "reconciliation_id"))
        object.__setattr__(self, "scheduled_source_id", _opt_text(self.scheduled_source_id, "scheduled_source_id"))
        object.__setattr__(self, "observed_source_id", _opt_text(self.observed_source_id, "observed_source_id"))
        if isinstance(self.date_tolerance_days, bool) or not isinstance(self.date_tolerance_days, int) or self.date_tolerance_days < 0:
            raise ValueError("date_tolerance_days must be a non-negative integer")
        if not isinstance(self.time_tolerance, timedelta) or self.time_tolerance < timedelta(0):
            raise ValueError("time_tolerance must be a non-negative timedelta")
        if isinstance(self.ignore_event_types, (str, bytes)):
            raise TypeError("ignore_event_types must be a collection of LifecycleEventType values")
        object.__setattr__(
            self,
            "ignore_event_types",
            frozenset(LifecycleEventType(t) for t in self.ignore_event_types),
        )
        for attr in ("flag_missing_observed", "flag_unexpected_observed"):
            if type(getattr(self, attr)) is not bool:
                raise TypeError(f"{attr} must be a bool")
