"""Base composable lifecycle profile models and validation contracts (Section 24).

Profiles declare applicable event categories, event types, required dependencies,
permissible state transitions, configurable representative patterns, and
sector-specific operational milestones. Product-specific dates and rules remain
external specification inputs.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from ....core.conventions.settlement.enums import SettlementMethod
from ...specifications.identifiers import _text
from ..base import BaseLifecycle
from ..enums import LifecycleEventCategory, LifecycleEventType
from ..types import LifecycleEvent, LifecycleSchedule, _freeze_mapping, _opt_text

__all__ = (
    "ProfileAxis",
    "DependencyRule",
    "TransitionRule",
    "OperationalMilestoneSpec",
    "LifecyclePattern",
    "ProfileValidationReport",
    "LifecycleProfile",
    "InstrumentLifecycleProfile",
    "CommodityLifecycleProfile",
    "ALL_SETTLEMENT_METHODS",
)

ALL_SETTLEMENT_METHODS: frozenset[SettlementMethod] = frozenset(SettlementMethod)


class ProfileAxis(StrEnum):
    """Composition axis of a lifecycle profile."""

    INSTRUMENT = "instrument"
    COMMODITY = "commodity"
    COMPOSED = "composed"


@dataclass(frozen=True, slots=True)
class DependencyRule:
    """Declarative prerequisite relationship between two lifecycle event types."""

    prerequisite: LifecycleEventType
    dependant: LifecycleEventType
    required: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        pre = LifecycleEventType(self.prerequisite)
        dep = LifecycleEventType(self.dependant)
        if pre is dep:
            raise ValueError(f"DependencyRule cannot reference itself ({pre.value!r})")
        object.__setattr__(self, "prerequisite", pre)
        object.__setattr__(self, "dependant", dep)
        if type(self.required) is not bool:
            raise TypeError("required must be a bool")


@dataclass(frozen=True, slots=True)
class TransitionRule:
    """Permissible lifecycle state transition triggered by a contractual event."""

    from_state: str
    to_state: str
    trigger_event: LifecycleEventType | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "from_state", _text(self.from_state, "from_state").lower())
        object.__setattr__(self, "to_state", _text(self.to_state, "to_state").lower())
        if self.trigger_event is not None:
            object.__setattr__(self, "trigger_event", LifecycleEventType(self.trigger_event))


@dataclass(frozen=True, slots=True)
class OperationalMilestoneSpec:
    """Sector-specific or user-defined operational lifecycle milestone."""

    milestone_code: str
    category: LifecycleEventCategory
    mapped_event_type: LifecycleEventType
    description: str = ""
    required: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "milestone_code", _text(self.milestone_code, "milestone_code").lower()
        )
        object.__setattr__(self, "category", LifecycleEventCategory(self.category))
        object.__setattr__(self, "mapped_event_type", LifecycleEventType(self.mapped_event_type))
        if type(self.required) is not bool:
            raise TypeError("required must be a bool")


@dataclass(frozen=True, slots=True)
class LifecyclePattern:
    """Configurable representative lifecycle stage sequence (Section 24.2).

    Patterns describe common contractual flows without forcing a mandatory event
    ordering onto every product.
    """

    pattern_id: str
    name: str
    stages: tuple[LifecycleEventType, ...]
    description: str = ""
    is_default: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "pattern_id", _text(self.pattern_id, "pattern_id"))
        object.__setattr__(self, "name", _text(self.name, "name"))
        st = tuple(LifecycleEventType(s) for s in self.stages)
        if not st:
            raise ValueError("LifecyclePattern.stages must contain at least one event type")
        object.__setattr__(self, "stages", st)
        if type(self.is_default) is not bool:
            raise TypeError("is_default must be a bool")


@dataclass(frozen=True, slots=True)
class ProfileValidationReport:
    """Outcome of validating a lifecycle or event sequence against a profile."""

    profile_id: str
    valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleProfile:
    """Immutable declarative lifecycle profile defining applicable events, dependencies, and transitions."""

    profile_id: str
    axis: ProfileAxis
    name: str
    description: str = ""
    event_categories: frozenset[LifecycleEventCategory] = frozenset()
    event_types: frozenset[LifecycleEventType] = frozenset()
    required_event_types: frozenset[LifecycleEventType] = frozenset()
    dependencies: tuple[DependencyRule, ...] = ()
    permissible_transitions: tuple[TransitionRule, ...] = ()
    patterns: tuple[LifecyclePattern, ...] = ()
    operational_milestones: tuple[OperationalMilestoneSpec, ...] = ()
    supports_recurring_events: bool = False
    supports_provisional_pricing: bool = False
    supports_physical_delivery: bool = False
    supports_cash_settlement: bool = True
    allows_custom_operational_events: bool = True
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "profile_id", _text(self.profile_id, "profile_id"))
        object.__setattr__(self, "axis", ProfileAxis(self.axis))
        object.__setattr__(self, "name", _text(self.name, "name"))

        req_types = frozenset(LifecycleEventType(t) for t in self.required_event_types)
        ev_types = frozenset(LifecycleEventType(t) for t in self.event_types) | req_types
        deps = tuple(self.dependencies)
        for d in deps:
            if not isinstance(d, DependencyRule):
                raise TypeError("dependencies must contain DependencyRule instances")
            ev_types = ev_types | {d.prerequisite, d.dependant}
        milestones = tuple(self.operational_milestones)
        for m in milestones:
            if not isinstance(m, OperationalMilestoneSpec):
                raise TypeError("operational_milestones must contain OperationalMilestoneSpec instances")
            ev_types = ev_types | {m.mapped_event_type}

        cats = frozenset(LifecycleEventCategory(c) for c in self.event_categories) | frozenset(
            t.category for t in ev_types
        )
        object.__setattr__(self, "event_categories", cats)
        object.__setattr__(self, "event_types", ev_types)
        object.__setattr__(self, "required_event_types", req_types)
        object.__setattr__(self, "dependencies", deps)
        object.__setattr__(self, "permissible_transitions", tuple(self.permissible_transitions))
        object.__setattr__(self, "patterns", tuple(self.patterns))
        object.__setattr__(self, "operational_milestones", milestones)
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))

    def is_event_permitted(self, event_type: LifecycleEventType | str) -> bool:
        """Return True if ``event_type`` (or its category) is permitted by this profile."""
        et = LifecycleEventType(event_type)
        return et in self.event_types or et.category in self.event_categories

    def is_transition_permitted(
        self,
        from_state: str,
        to_state: str,
        *,
        trigger_event: LifecycleEventType | str | None = None,
    ) -> bool:
        """Check whether ``from_state -> to_state`` is allowed by declared transition rules."""
        if not self.permissible_transitions:
            return True
        fs = from_state.strip().lower()
        ts = to_state.strip().lower()
        trig = LifecycleEventType(trigger_event) if trigger_event is not None else None
        for rule in self.permissible_transitions:
            if rule.from_state == fs and rule.to_state == ts:
                if trig is None or rule.trigger_event is None or rule.trigger_event is trig:
                    return True
        return False

    def get_pattern(self, pattern_id: str | None = None) -> LifecyclePattern | None:
        """Look up a representative pattern by ID, or return the default pattern if omitted."""
        if not self.patterns:
            return None
        if pattern_id is None:
            for pat in self.patterns:
                if pat.is_default:
                    return pat
            return self.patterns[0]
        for pat in self.patterns:
            if pat.pattern_id == pattern_id:
                return pat
        return None

    def get_milestone(self, milestone_code: str) -> OperationalMilestoneSpec | None:
        code = milestone_code.strip().lower()
        for m in self.operational_milestones:
            if m.milestone_code == code:
                return m
        return None

    def validate_lifecycle(
        self,
        source: BaseLifecycle | LifecycleSchedule | Iterable[LifecycleEvent],
        *,
        strict_required: bool = False,
    ) -> ProfileValidationReport:
        """Validate lifecycle events against this profile's permitted categories and dependencies."""
        if isinstance(source, BaseLifecycle):
            events = source.get_events()
        elif isinstance(source, LifecycleSchedule):
            events = source.events
        else:
            events = tuple(source)

        errors: list[str] = []
        warnings: list[str] = []
        present_types: set[LifecycleEventType] = set()

        for ev in events:
            try:
                et = LifecycleEventType(ev.event_type)
            except ValueError:
                if not self.allows_custom_operational_events:
                    errors.append(f"Unknown event type {ev.event_type!r} not permitted by profile")
                continue
            present_types.add(et)
            if not self.is_event_permitted(et):
                errors.append(
                    f"Event type {et.value!r} (category {et.category.value!r}) is not permitted by profile {self.profile_id!r}"
                )

        if strict_required:
            for req in sorted(self.required_event_types, key=lambda x: x.value):
                if req not in present_types:
                    errors.append(
                        f"Required lifecycle event type {req.value!r} is missing for profile {self.profile_id!r}"
                    )

        for dep in self.dependencies:
            if dep.required and dep.dependant in present_types and dep.prerequisite not in present_types:
                warnings.append(
                    f"Event {dep.dependant.value!r} is present without declared prerequisite {dep.prerequisite.value!r}"
                )

        return ProfileValidationReport(
            profile_id=self.profile_id,
            valid=(len(errors) == 0),
            errors=tuple(errors),
            warnings=tuple(warnings),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentLifecycleProfile(LifecycleProfile):
    """Lifecycle profile along the financial/commercial instrument axis."""

    axis: ProfileAxis = ProfileAxis.INSTRUMENT
    instrument_family: str
    supported_settlement_methods: frozenset[SettlementMethod] = ALL_SETTLEMENT_METHODS

    def __post_init__(self) -> None:
        LifecycleProfile.__post_init__(self)
        object.__setattr__(
            self, "instrument_family", _text(self.instrument_family, "instrument_family").lower()
        )
        object.__setattr__(
            self,
            "supported_settlement_methods",
            frozenset(SettlementMethod(m) for m in self.supported_settlement_methods),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CommodityLifecycleProfile(LifecycleProfile):
    """Lifecycle profile along the underlying commodity sector axis."""

    axis: ProfileAxis = ProfileAxis.COMMODITY
    commodity_sector: str
    commodity_group: str = ""

    def __post_init__(self) -> None:
        LifecycleProfile.__post_init__(self)
        object.__setattr__(
            self, "commodity_sector", _text(self.commodity_sector, "commodity_sector").lower()
        )
        grp = _opt_text(self.commodity_group, "commodity_group")
        object.__setattr__(self, "commodity_group", grp.lower() if grp else self.commodity_sector)
