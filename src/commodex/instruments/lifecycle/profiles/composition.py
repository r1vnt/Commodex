"""Two-axis composition of instrument and commodity lifecycle profiles (Section 24)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ....core.conventions.settlement.enums import SettlementMethod
from ..enums import LifecycleEventCategory, LifecycleEventType
from .base import (
    CommodityLifecycleProfile,
    DependencyRule,
    InstrumentLifecycleProfile,
    LifecyclePattern,
    LifecycleProfile,
    OperationalMilestoneSpec,
    ProfileAxis,
    TransitionRule,
)

__all__ = (
    "ComposedLifecycleProfile",
    "compose_lifecycle_profile",
)

_CASH_METHODS = frozenset(
    {SettlementMethod.CASH, SettlementMethod.NET_CASH, SettlementMethod.GROSS_CASH}
)
_PHYSICAL_METHODS = frozenset(
    {
        SettlementMethod.PHYSICAL,
        SettlementMethod.NET_PHYSICAL,
        SettlementMethod.GROSS_PHYSICAL,
        SettlementMethod.IN_KIND,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ComposedLifecycleProfile(LifecycleProfile):
    """Validated lifecycle profile composed from an instrument axis and optional commodity axis."""

    axis: ProfileAxis = ProfileAxis.COMPOSED
    instrument_profile_id: str
    commodity_profile_id: str | None = None
    settlement_method: SettlementMethod | None = None

    def __post_init__(self) -> None:
        LifecycleProfile.__post_init__(self)
        if self.settlement_method is not None:
            object.__setattr__(
                self, "settlement_method", SettlementMethod(self.settlement_method)
            )


def _detect_dependency_cycle(deps: tuple[DependencyRule, ...]) -> None:
    adj: dict[LifecycleEventType, set[LifecycleEventType]] = {}
    for d in deps:
        adj.setdefault(d.prerequisite, set()).add(d.dependant)
    visiting: set[LifecycleEventType] = set()
    visited: set[LifecycleEventType] = set()

    def _dfs(node: LifecycleEventType) -> None:
        if node in visiting:
            raise ValueError(f"Circular lifecycle profile dependency involving {node.value!r}")
        if node in visited:
            return
        visiting.add(node)
        for nxt in sorted(adj.get(node, ()), key=lambda x: x.value):
            _dfs(nxt)
        visiting.remove(node)
        visited.add(node)

    for start in sorted(adj.keys(), key=lambda x: x.value):
        _dfs(start)


def compose_lifecycle_profile(
    instrument_profile: InstrumentLifecycleProfile,
    commodity_profile: CommodityLifecycleProfile | None = None,
    *,
    profile_id: str | None = None,
    settlement_method: SettlementMethod | str | None = None,
    extra_categories: Iterable[LifecycleEventCategory | str] = (),
    extra_event_types: Iterable[LifecycleEventType | str] = (),
    exclude_event_types: Iterable[LifecycleEventType | str] = (),
    extra_dependencies: Iterable[DependencyRule] = (),
    extra_transitions: Iterable[TransitionRule] = (),
    extra_milestones: Iterable[OperationalMilestoneSpec] = (),
    custom_pattern: LifecyclePattern | None = None,
) -> ComposedLifecycleProfile:
    """Compose an instrument lifecycle profile and commodity profile into a validated profile.

    Validates settlement-method compatibility and dependency graph acyclicity
    while allowing custom operational milestones and configurable patterns.
    """
    if not isinstance(instrument_profile, InstrumentLifecycleProfile):
        raise TypeError("instrument_profile must be an InstrumentLifecycleProfile")
    if commodity_profile is not None and not isinstance(commodity_profile, CommodityLifecycleProfile):
        raise TypeError("commodity_profile must be a CommodityLifecycleProfile or None")

    eff_method = SettlementMethod(settlement_method) if settlement_method is not None else None
    if eff_method is not None and eff_method not in instrument_profile.supported_settlement_methods:
        raise ValueError(
            f"Settlement method {eff_method.value!r} is not supported by instrument profile "
            f"{instrument_profile.profile_id!r}"
        )

    excluded = frozenset(LifecycleEventType(t) for t in exclude_event_types)
    if eff_method in _CASH_METHODS:
        # Pure cash settlement does not require physical delivery lifecycle events
        excluded = excluded | frozenset(
            {
                LifecycleEventType.FIRST_DELIVERY,
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.PARTIAL_DELIVERY,
                LifecycleEventType.DELIVERY_END,
                LifecycleEventType.LAST_DELIVERY,
                LifecycleEventType.PHYSICAL_SETTLEMENT,
            }
        )

    cats = set(instrument_profile.event_categories) | {
        LifecycleEventCategory(c) for c in extra_categories
    }
    ev_types = set(instrument_profile.event_types) | {
        LifecycleEventType(t) for t in extra_event_types
    }
    req_types = set(instrument_profile.required_event_types)
    deps: list[DependencyRule] = list(instrument_profile.dependencies)
    transitions: list[TransitionRule] = list(instrument_profile.permissible_transitions)
    patterns: list[LifecyclePattern] = list(instrument_profile.patterns)
    milestones: list[OperationalMilestoneSpec] = list(instrument_profile.operational_milestones)

    supports_recurring = instrument_profile.supports_recurring_events
    supports_provisional = instrument_profile.supports_provisional_pricing
    supports_physical = instrument_profile.supports_physical_delivery
    supports_cash = instrument_profile.supports_cash_settlement
    allows_custom = instrument_profile.allows_custom_operational_events

    if commodity_profile is not None:
        cats |= set(commodity_profile.event_categories)
        ev_types |= set(commodity_profile.event_types)
        if eff_method not in _CASH_METHODS:
            req_types |= set(commodity_profile.required_event_types)
            deps.extend(commodity_profile.dependencies)
            milestones.extend(commodity_profile.operational_milestones)
        else:
            # Keep non-delivery commodity milestones (e.g. index observation, delivery election)
            for m in commodity_profile.operational_milestones:
                if m.mapped_event_type not in excluded:
                    milestones.append(m)
        transitions.extend(commodity_profile.permissible_transitions)
        patterns.extend(commodity_profile.patterns)
        supports_recurring = supports_recurring or commodity_profile.supports_recurring_events
        supports_provisional = supports_provisional or commodity_profile.supports_provisional_pricing
        supports_physical = supports_physical and commodity_profile.supports_physical_delivery
        supports_cash = supports_cash or commodity_profile.supports_cash_settlement
        allows_custom = allows_custom or commodity_profile.allows_custom_operational_events

    deps.extend(extra_dependencies)
    transitions.extend(extra_transitions)
    milestones.extend(extra_milestones)
    if custom_pattern is not None:
        patterns.insert(0, custom_pattern)

    # Filter excluded event types cleanly and deduplicate preserving order
    filtered_deps = tuple(
        dict.fromkeys(
            d for d in deps if d.prerequisite not in excluded and d.dependant not in excluded
        )
    )
    _detect_dependency_cycle(filtered_deps)

    filtered_milestones = tuple(
        dict.fromkeys(m for m in milestones if m.mapped_event_type not in excluded)
    )
    filtered_transitions = tuple(dict.fromkeys(transitions))
    filtered_patterns = tuple(dict.fromkeys(patterns))
    final_ev_types = frozenset(ev_types - excluded)
    final_req_types = frozenset(req_types - excluded)
    final_cats = frozenset(cats) if not excluded else frozenset(
        c for c in cats if any(t.category is c for t in final_ev_types)
    )

    if eff_method in _CASH_METHODS:
        supports_physical = False
    elif eff_method in _PHYSICAL_METHODS:
        supports_physical = True

    comp_id = profile_id or (
        f"{instrument_profile.profile_id}+{commodity_profile.profile_id}"
        if commodity_profile is not None
        else f"{instrument_profile.profile_id}.COMPOSED"
    )
    comp_name = (
        f"{commodity_profile.name} {instrument_profile.name}"
        if commodity_profile is not None
        else instrument_profile.name
    )

    return ComposedLifecycleProfile(
        profile_id=comp_id,
        name=comp_name,
        description=(
            f"Composed lifecycle profile combining {instrument_profile.profile_id}"
            + (f" and {commodity_profile.profile_id}" if commodity_profile else "")
        ),
        instrument_profile_id=instrument_profile.profile_id,
        commodity_profile_id=commodity_profile.profile_id if commodity_profile else None,
        settlement_method=eff_method,
        event_categories=final_cats,
        event_types=final_ev_types,
        required_event_types=final_req_types,
        dependencies=filtered_deps,
        permissible_transitions=filtered_transitions,
        patterns=filtered_patterns,
        operational_milestones=filtered_milestones,
        supports_recurring_events=supports_recurring,
        supports_provisional_pricing=supports_provisional,
        supports_physical_delivery=supports_physical,
        supports_cash_settlement=supports_cash,
        allows_custom_operational_events=allows_custom,
    )
