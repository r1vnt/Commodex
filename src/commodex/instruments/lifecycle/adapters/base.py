"""Pluggable external lifecycle provider protocols and base adapter (Section 25).

Defines all 11 capability-specific provider protocols so downstream users can
connect exchange feeds, clearing houses, PRAs, payment processors, logistics
terminals, warehouses, and registries without modifying Commodex.
"""

from __future__ import annotations

from abc import ABC
from collections.abc import Iterable
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.exceptions import CommodexError
from ...specifications.identifiers import _text
from ..delivery.types import DeliveryRecord
from ..exercise.types import AssignmentRecord, ExerciseRecord
from ..fixing.types import ObservedFixingRecord
from ..nominations.types import AllocationRecord, NominationRecord
from ..notices.types import NoticeRecord
from ..queries.events import _compare_points, event_reference_point
from ..settlement.types import SettlementLifecycleRecord
from ..types import LifecycleEvent, LifecycleSchedule, TemporalPoint, _temporal_point

__all__ = (
    "LifecycleAdapterError",
    "LifecycleProviderCategory",
    "LifecycleEventProvider",
    "LifecycleScheduleProvider",
    "NoticeProvider",
    "ExerciseEventProvider",
    "DeliveryEventProvider",
    "NominationEventProvider",
    "FixingEventProvider",
    "SettlementEventProvider",
    "PaymentEventProvider",
    "AmendmentProvider",
    "HistoricalLifecycleProvider",
    "BaseLifecycleAdapter",
    "filter_events_window",
)


class LifecycleAdapterError(CommodexError, ValueError):
    """Raised when an external lifecycle adapter fails to load, parse, or resolve data."""


class LifecycleProviderCategory(StrEnum):
    """External lifecycle data-source categories."""

    EXCHANGE = "exchange"
    CLEARING_HOUSE = "clearing_house"
    PRA = "pra"
    MARKET_DATA_VENDOR = "market_data_vendor"
    PAYMENT_PROCESSOR = "payment_processor"
    LOGISTICS_TERMINAL = "logistics_terminal"
    WAREHOUSE_OPERATOR = "warehouse_operator"
    REGISTRY = "registry"
    TSO_SYSTEM_OPERATOR = "tso_system_operator"
    INTERNAL_SYSTEM = "internal_system"
    USER_CONFIGURATION = "user_configuration"
    CUSTOM = "custom"


@runtime_checkable
class LifecycleEventProvider(Protocol):
    """Supplies observed and/or scheduled lifecycle events."""

    @property
    def provider_id(self) -> str: ...

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]: ...


@runtime_checkable
class LifecycleScheduleProvider(Protocol):
    """Supplies externally generated or official venue lifecycle schedules."""

    @property
    def provider_id(self) -> str: ...

    def get_schedule(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> LifecycleSchedule | None: ...


@runtime_checkable
class NoticeProvider(Protocol):
    """Supplies delivery, exercise, and contractual notices."""

    @property
    def provider_id(self) -> str: ...

    def get_notices(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NoticeRecord, ...]: ...


@runtime_checkable
class ExerciseEventProvider(Protocol):
    """Supplies option exercise and assignment records."""

    @property
    def provider_id(self) -> str: ...

    def get_exercises(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ExerciseRecord, ...]: ...

    def get_assignments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AssignmentRecord, ...]: ...


@runtime_checkable
class DeliveryEventProvider(Protocol):
    """Supplies physical commodity delivery confirmations."""

    @property
    def provider_id(self) -> str: ...

    def get_deliveries(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[DeliveryRecord, ...]: ...


@runtime_checkable
class NominationEventProvider(Protocol):
    """Supplies shipper nominations and operator allocation records."""

    @property
    def provider_id(self) -> str: ...

    def get_nominations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NominationRecord, ...]: ...

    def get_allocations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AllocationRecord, ...]: ...


@runtime_checkable
class FixingEventProvider(Protocol):
    """Supplies externally published benchmark fixing observations."""

    @property
    def provider_id(self) -> str: ...

    def get_fixings(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ObservedFixingRecord, ...]: ...


@runtime_checkable
class SettlementEventProvider(Protocol):
    """Supplies settlement confirmations and settlement lifecycle records."""

    @property
    def provider_id(self) -> str: ...

    def get_settlements(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[SettlementLifecycleRecord, ...]: ...


@runtime_checkable
class PaymentEventProvider(Protocol):
    """Supplies payment due/received/failure confirmation events."""

    @property
    def provider_id(self) -> str: ...

    def get_payment_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]: ...


@runtime_checkable
class AmendmentProvider(Protocol):
    """Supplies contract, rule, or schedule amendment events."""

    @property
    def provider_id(self) -> str: ...

    def get_amendments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]: ...


@runtime_checkable
class HistoricalLifecycleProvider(Protocol):
    """Supplies strictly point-in-time historical lifecycle event records."""

    @property
    def provider_id(self) -> str: ...

    def get_historical_events(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]: ...


def _knowledge_point(ev: LifecycleEvent) -> TemporalPoint | None:
    return ev.recorded_at or ev.published_at or ev.occurred_at or ev.scheduled_at


def filter_events_window(
    events: Iterable[LifecycleEvent],
    *,
    start: date | datetime | UTCTimestamp | None = None,
    end: date | datetime | UTCTimestamp | None = None,
    as_of: date | datetime | UTCTimestamp | None = None,
) -> tuple[LifecycleEvent, ...]:
    """Filter lifecycle events by temporal window ``[start, end]`` and knowledge cutoff ``as_of``."""
    st = _temporal_point(start, "start")
    en = _temporal_point(end, "end")
    cutoff = _temporal_point(as_of, "as_of")
    if st is not None and en is not None and _compare_points(st, en) > 0:
        raise ValueError("start cannot follow end")

    out: list[LifecycleEvent] = []
    for ev in events:
        if cutoff is not None:
            known = _knowledge_point(ev)
            if known is not None and _compare_points(known, cutoff) > 0:
                continue
        if st is not None or en is not None:
            ref = event_reference_point(ev, prefer_occurred=True)
            if ref is None:
                continue
            if st is not None and _compare_points(ref, st) < 0:
                continue
            if en is not None and _compare_points(ref, en) > 0:
                continue
        out.append(ev)
    return tuple(out)


class BaseLifecycleAdapter(ABC):
    """Common identity and point-in-time helper base for external lifecycle adapters."""

    def __init__(
        self,
        provider_id: str,
        *,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.USER_CONFIGURATION,
    ) -> None:
        self._provider_id = _text(provider_id, "provider_id")
        self._category = LifecycleProviderCategory(category)

    @property
    def provider_id(self) -> str:
        return self._provider_id

    @property
    def category(self) -> LifecycleProviderCategory:
        return self._category
