"""Dedicated physical delivery and nomination/allocation providers (Section 25.1)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..delivery.types import DeliveryRecord
from ..nominations.types import AllocationRecord, NominationRecord
from ..queries.events import _compare_points
from ..types import _temporal_point
from .base import BaseLifecycleAdapter, LifecycleProviderCategory

__all__ = (
    "InMemoryDeliveryProvider",
    "CallbackDeliveryProvider",
    "InMemoryNominationProvider",
)


class InMemoryDeliveryProvider(BaseLifecycleAdapter):
    """In-memory implementation of :class:`DeliveryEventProvider`."""

    def __init__(
        self,
        provider_id: str = "delivery.memory",
        *,
        deliveries: Iterable[DeliveryRecord] = (),
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.LOGISTICS_TERMINAL,
    ) -> None:
        super().__init__(provider_id, category=category)
        self._by_inst: dict[str, list[DeliveryRecord]] = {}
        for d in deliveries:
            self.add_delivery(d)

    def add_delivery(self, delivery: DeliveryRecord) -> None:
        if not isinstance(delivery, DeliveryRecord):
            raise TypeError("delivery must be a DeliveryRecord")
        self._by_inst.setdefault(str(delivery.instrument_id), []).append(delivery)

    def get_deliveries(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[DeliveryRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        items = self._by_inst.get(str(instrument_id), ())
        if cutoff is None:
            return tuple(items)
        return tuple(d for d in items if _compare_points(d.delivered_at, cutoff) <= 0)


class CallbackDeliveryProvider(BaseLifecycleAdapter):
    """Adapts a logistics/terminal/warehouse/registry callable into a :class:`DeliveryEventProvider`."""

    def __init__(
        self,
        provider_id: str,
        fetch_fn: Callable[[str], Iterable[DeliveryRecord]],
        *,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.LOGISTICS_TERMINAL,
    ) -> None:
        super().__init__(provider_id, category=category)
        if not callable(fetch_fn):
            raise TypeError("fetch_fn must be callable")
        self._fetch_fn = fetch_fn

    def get_deliveries(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[DeliveryRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        items = tuple(self._fetch_fn(str(instrument_id)))
        if cutoff is None:
            return items
        return tuple(d for d in items if _compare_points(d.delivered_at, cutoff) <= 0)


class InMemoryNominationProvider(BaseLifecycleAdapter):
    """In-memory implementation of :class:`NominationEventProvider`."""

    def __init__(
        self,
        provider_id: str = "nominations.memory",
        *,
        nominations: Iterable[NominationRecord] = (),
        allocations: Iterable[AllocationRecord] = (),
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.TSO_SYSTEM_OPERATOR,
    ) -> None:
        super().__init__(provider_id, category=category)
        self._noms: dict[str, list[NominationRecord]] = {}
        self._allocs: dict[str, list[AllocationRecord]] = {}
        for n in nominations:
            self.add_nomination(n)
        for a in allocations:
            self.add_allocation(a)

    def add_nomination(self, nomination: NominationRecord) -> None:
        if not isinstance(nomination, NominationRecord):
            raise TypeError("nomination must be a NominationRecord")
        self._noms.setdefault(str(nomination.instrument_id), []).append(nomination)

    def add_allocation(self, allocation: AllocationRecord) -> None:
        if not isinstance(allocation, AllocationRecord):
            raise TypeError("allocation must be an AllocationRecord")
        self._allocs.setdefault(str(allocation.instrument_id), []).append(allocation)

    def get_nominations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NominationRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        items = self._noms.get(str(instrument_id), ())
        if cutoff is None:
            return tuple(items)
        return tuple(n for n in items if _compare_points(n.submitted_at, cutoff) <= 0)

    def get_allocations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AllocationRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        items = self._allocs.get(str(instrument_id), ())
        if cutoff is None:
            return tuple(items)
        return tuple(a for a in items if _compare_points(a.allocated_at, cutoff) <= 0)
