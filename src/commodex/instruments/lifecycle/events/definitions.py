"""Declarative event-type definitions (defaults, allowed classes, and prerequisite hints)."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from ..enums import LifecycleEventCategory, LifecycleEventType, LifecycleTriggerType
from .priorities import DEFAULT_EVENT_PRIORITIES
from .types import EventClass

__all__ = (
    "EventDefinition",
    "DEFAULT_EVENT_DEFINITIONS",
    "get_event_definition",
    "list_event_definitions",
)


@dataclass(frozen=True, slots=True)
class EventDefinition:
    """Metadata describing the semantics and default expectations of a :class:`LifecycleEventType`."""

    event_type: LifecycleEventType
    category: LifecycleEventCategory
    default_class: EventClass
    allowed_classes: frozenset[EventClass]
    default_trigger: LifecycleTriggerType
    default_priority: int
    requires_observation_to_complete: bool = True
    typical_prerequisites: tuple[LifecycleEventType, ...] = ()


_DERIVED_DEFAULT_TYPES: frozenset[LifecycleEventType] = frozenset(
    {
        LifecycleEventType.ASSIGNMENT,
        LifecycleEventType.POSITION_CREATION,
        LifecycleEventType.PRICE_DETERMINATION,
        LifecycleEventType.FINAL_SETTLEMENT,
        LifecycleEventType.CASH_SETTLEMENT,
        LifecycleEventType.PHYSICAL_SETTLEMENT,
        LifecycleEventType.PROVISIONAL_INVOICE,
        LifecycleEventType.FINAL_INVOICE,
        LifecycleEventType.INVOICE_ADJUSTMENT,
        LifecycleEventType.TRUE_UP,
        LifecycleEventType.DISCHARGE,
        LifecycleEventType.COMPLETION,
    }
)

_OBSERVED_DEFAULT_TYPES: frozenset[LifecycleEventType] = frozenset(
    {
        LifecycleEventType.SUSPENSION,
        LifecycleEventType.RESUMPTION,
        LifecycleEventType.DELIVERY_NOTICE,
        LifecycleEventType.NOTICE_ACCEPTANCE,
        LifecycleEventType.EXERCISE,
        LifecycleEventType.PARTIAL_DELIVERY,
        LifecycleEventType.NOMINATION,
        LifecycleEventType.RENOMINATION,
        LifecycleEventType.FIXING_CORRECTION,
        LifecycleEventType.BENCHMARK_PUBLICATION,
        LifecycleEventType.BENCHMARK_REVISION,
        LifecycleEventType.PAYMENT_RECEIVED,
        LifecycleEventType.PAYMENT_FAILURE,
        LifecycleEventType.AMENDMENT,
        LifecycleEventType.NOVATION,
        LifecycleEventType.CORRECTION,
        LifecycleEventType.EARLY_TERMINATION,
        LifecycleEventType.CANCELLATION,
        LifecycleEventType.DEFAULT,
    }
)

_TYPICAL_PREREQS: Mapping[LifecycleEventType, tuple[LifecycleEventType, ...]] = MappingProxyType(
    {
        LifecycleEventType.PRICE_DETERMINATION: (LifecycleEventType.LAST_FIXING,),
        LifecycleEventType.FINAL_SETTLEMENT: (LifecycleEventType.PRICE_DETERMINATION,),
        LifecycleEventType.ASSIGNMENT: (LifecycleEventType.EXERCISE,),
        LifecycleEventType.POSITION_CREATION: (LifecycleEventType.ASSIGNMENT,),
        LifecycleEventType.FINAL_INVOICE: (LifecycleEventType.DELIVERY_END,),
        LifecycleEventType.PAYMENT_RECEIVED: (LifecycleEventType.PAYMENT_DUE,),
        LifecycleEventType.TRUE_UP: (LifecycleEventType.PROVISIONAL_INVOICE, LifecycleEventType.FINAL_INVOICE),
        LifecycleEventType.DISCHARGE: (LifecycleEventType.PAYMENT_RECEIVED,),
        LifecycleEventType.COMPLETION: (LifecycleEventType.DISCHARGE,),
    }
)


def _build_default_definition(ev: LifecycleEventType) -> EventDefinition:
    if ev in _DERIVED_DEFAULT_TYPES:
        default_cls = EventClass.DERIVED
        trigger = LifecycleTriggerType.RELATIVE
    elif ev in _OBSERVED_DEFAULT_TYPES:
        default_cls = EventClass.OBSERVED
        trigger = LifecycleTriggerType.EXTERNAL
    else:
        default_cls = EventClass.SCHEDULED
        trigger = LifecycleTriggerType.DATE_BASED
    return EventDefinition(
        event_type=ev,
        category=ev.category,
        default_class=default_cls,
        allowed_classes=frozenset(EventClass),
        default_trigger=trigger,
        default_priority=DEFAULT_EVENT_PRIORITIES[ev],
        requires_observation_to_complete=(ev not in {LifecycleEventType.ARCHIVAL}),
        typical_prerequisites=_TYPICAL_PREREQS.get(ev, ()),
    )


DEFAULT_EVENT_DEFINITIONS: Mapping[LifecycleEventType, EventDefinition] = MappingProxyType(
    {ev: _build_default_definition(ev) for ev in LifecycleEventType}
)


def get_event_definition(event_type: LifecycleEventType | str) -> EventDefinition:
    """Return the declarative :class:`EventDefinition` for ``event_type``."""
    return DEFAULT_EVENT_DEFINITIONS[LifecycleEventType(event_type)]


def list_event_definitions(
    *,
    category: LifecycleEventCategory | str | None = None,
) -> tuple[EventDefinition, ...]:
    """List event definitions in deterministic priority order, optionally filtered by category."""
    cat = LifecycleEventCategory(category) if category is not None else None
    items = [d for d in DEFAULT_EVENT_DEFINITIONS.values() if cat is None or d.category is cat]
    return tuple(sorted(items, key=lambda d: (d.default_priority, d.event_type.value)))
