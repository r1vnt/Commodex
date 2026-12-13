"""Contractual intra-day / same-date event priorities and exchange-defined ordering profiles."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ...specifications.identifiers import VenueId, _text
from ..enums import LifecycleEventCategory, LifecycleEventType
from ..types import LifecycleEvent

__all__ = (
    "CATEGORY_BASE_PRIORITY",
    "DEFAULT_EVENT_PRIORITIES",
    "ExchangeOrderingProfile",
    "get_event_priority",
)

# Lower integer = higher precedence when multiple events occur on the same date/timestamp
CATEGORY_BASE_PRIORITY: Mapping[LifecycleEventCategory, int] = MappingProxyType(
    {
        LifecycleEventCategory.CREATION: 100,
        LifecycleEventCategory.LISTING: 200,
        LifecycleEventCategory.TRADING: 300,
        LifecycleEventCategory.POSITION_MANAGEMENT: 350,
        LifecycleEventCategory.NOMINATIONS: 400,
        LifecycleEventCategory.PRICING: 450,
        LifecycleEventCategory.FIXING: 500,
        LifecycleEventCategory.PUBLICATION: 550,
        LifecycleEventCategory.EXERCISE: 600,
        LifecycleEventCategory.ASSIGNMENT: 650,
        LifecycleEventCategory.EXPIRY: 700,
        LifecycleEventCategory.NOTICES: 750,
        LifecycleEventCategory.DELIVERY: 800,
        LifecycleEventCategory.SETTLEMENT: 850,
        LifecycleEventCategory.INVOICING: 900,
        LifecycleEventCategory.PAYMENT: 950,
        LifecycleEventCategory.RECONCILIATION: 1000,
        LifecycleEventCategory.AMENDMENTS: 1050,
        LifecycleEventCategory.TERMINATION: 1100,
        LifecycleEventCategory.COMPLETION: 1200,
    }
)

_FINE_OFFSETS: Mapping[LifecycleEventType, int] = MappingProxyType(
    {
        LifecycleEventType.CREATION: 10,
        LifecycleEventType.CONTRACT_FORMATION: 20,
        LifecycleEventType.REGISTRATION: 30,
        LifecycleEventType.LISTING: 10,
        LifecycleEventType.SERIES_ACTIVATION: 20,
        LifecycleEventType.FIRST_TRADE: 30,
        LifecycleEventType.TRADING_OPEN: 10,
        LifecycleEventType.SUSPENSION: 20,
        LifecycleEventType.RESUMPTION: 30,
        LifecycleEventType.TRADING_CLOSE: 40,
        LifecycleEventType.LAST_TRADE: 50,
        LifecycleEventType.FIRST_POSITION: 10,
        LifecycleEventType.FIRST_HOLDING: 20,
        LifecycleEventType.LAST_HOLDING: 30,
        LifecycleEventType.LAST_POSITION: 40,
        LifecycleEventType.NOMINATION_OPEN: 10,
        LifecycleEventType.NOMINATION: 20,
        LifecycleEventType.RENOMINATION: 30,
        LifecycleEventType.NOMINATION_DEADLINE: 40,
        LifecycleEventType.PRICING_START: 10,
        LifecycleEventType.PRICING_END: 20,
        LifecycleEventType.PRICE_DETERMINATION: 30,
        LifecycleEventType.FIRST_FIXING: 10,
        LifecycleEventType.FIXING: 20,
        LifecycleEventType.LAST_FIXING: 30,
        LifecycleEventType.FIXING_CORRECTION: 40,
        LifecycleEventType.BENCHMARK_PUBLICATION: 10,
        LifecycleEventType.BENCHMARK_REVISION: 20,
        LifecycleEventType.EXERCISE_WINDOW_OPEN: 10,
        LifecycleEventType.EXERCISE: 20,
        LifecycleEventType.EXERCISE_DEADLINE: 30,
        LifecycleEventType.LAPSE: 40,
        LifecycleEventType.ASSIGNMENT: 10,
        LifecycleEventType.POSITION_CREATION: 20,
        LifecycleEventType.EXPIRY: 10,
        LifecycleEventType.MATURITY: 20,
        LifecycleEventType.PROMPT_DATE: 30,
        LifecycleEventType.FIRST_NOTICE: 10,
        LifecycleEventType.DELIVERY_NOTICE: 20,
        LifecycleEventType.NOTICE_ACCEPTANCE: 30,
        LifecycleEventType.LAST_NOTICE: 40,
        LifecycleEventType.FIRST_DELIVERY: 10,
        LifecycleEventType.DELIVERY_START: 20,
        LifecycleEventType.PARTIAL_DELIVERY: 30,
        LifecycleEventType.DELIVERY_END: 40,
        LifecycleEventType.LAST_DELIVERY: 50,
        LifecycleEventType.DAILY_SETTLEMENT: 10,
        LifecycleEventType.FINAL_SETTLEMENT: 20,
        LifecycleEventType.CASH_SETTLEMENT: 30,
        LifecycleEventType.PHYSICAL_SETTLEMENT: 40,
        LifecycleEventType.PROVISIONAL_INVOICE: 10,
        LifecycleEventType.FINAL_INVOICE: 20,
        LifecycleEventType.INVOICE_ADJUSTMENT: 30,
        LifecycleEventType.PREMIUM_PAYMENT: 10,
        LifecycleEventType.PAYMENT_DUE: 20,
        LifecycleEventType.PAYMENT_RECEIVED: 30,
        LifecycleEventType.PAYMENT_FAILURE: 40,
        LifecycleEventType.QUANTITY_RECONCILIATION: 10,
        LifecycleEventType.QUALITY_RECONCILIATION: 20,
        LifecycleEventType.TRUE_UP: 30,
        LifecycleEventType.AMENDMENT: 10,
        LifecycleEventType.CORRECTION: 20,
        LifecycleEventType.ROLL_EXTENSION: 30,
        LifecycleEventType.NOVATION: 40,
        LifecycleEventType.NATURAL_TERMINATION: 10,
        LifecycleEventType.EARLY_TERMINATION: 20,
        LifecycleEventType.CANCELLATION: 30,
        LifecycleEventType.DEFAULT: 40,
        LifecycleEventType.DISCHARGE: 10,
        LifecycleEventType.COMPLETION: 20,
        LifecycleEventType.ARCHIVAL: 30,
    }
)

DEFAULT_EVENT_PRIORITIES: Mapping[LifecycleEventType, int] = MappingProxyType(
    {ev: CATEGORY_BASE_PRIORITY[ev.category] + _FINE_OFFSETS.get(ev, 0) for ev in LifecycleEventType}
)


@dataclass(frozen=True, slots=True)
class ExchangeOrderingProfile:
    """Venue- or exchange-specific same-day event priority overrides."""

    profile_id: str
    venue_id: VenueId | None = None
    event_priorities: Mapping[LifecycleEventType, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "profile_id", _text(self.profile_id, "profile_id"))
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", VenueId(self.venue_id))
        if not isinstance(self.event_priorities, Mapping):
            raise TypeError("event_priorities must be a mapping")
        cleaned: dict[LifecycleEventType, int] = {}
        for k, v in self.event_priorities.items():
            if isinstance(v, bool) or not isinstance(v, int):
                raise TypeError("priority values must be integers")
            cleaned[LifecycleEventType(k)] = v
        object.__setattr__(self, "event_priorities", MappingProxyType(cleaned))


def get_event_priority(
    event: LifecycleEvent | LifecycleEventType | str,
    *,
    exchange_profile: ExchangeOrderingProfile | None = None,
    overrides: Mapping[LifecycleEventType, int] | None = None,
) -> int:
    """Resolve the deterministic contractual/exchange priority integer (lower = earlier)."""
    if isinstance(event, LifecycleEvent):
        explicit = event.payload.get("priority")
        if isinstance(explicit, int) and not isinstance(explicit, bool):
            return explicit
        ev_type = event.event_type
    else:
        ev_type = event
    if isinstance(ev_type, LifecycleEventType):
        if overrides is not None and ev_type in overrides:
            return overrides[ev_type]
        if exchange_profile is not None and ev_type in exchange_profile.event_priorities:
            return exchange_profile.event_priorities[ev_type]
        return DEFAULT_EVENT_PRIORITIES[ev_type]
    return 9999
