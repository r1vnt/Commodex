"""Immutable fingerprinted snapshot adapter for reproducible historical replay (Section 25)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from hashlib import sha256
import json

from ....core.calendar.types import UTCTimestamp
from ..events.serialisation import event_fingerprint
from ..types import LifecycleEvent, TemporalPoint, _temporal_point
from .base import (
    BaseLifecycleAdapter,
    LifecycleEventProvider,
    LifecycleProviderCategory,
    filter_events_window,
)

__all__ = (
    "LifecycleAdapterSnapshot",
    "capture_adapter_snapshot",
)


class LifecycleAdapterSnapshot(BaseLifecycleAdapter):
    """Frozen, SHA-256-fingerprinted point-in-time snapshot of external lifecycle events."""

    def __init__(
        self,
        *,
        snapshot_id: str,
        source_provider_id: str,
        events_by_instrument: Mapping[str, tuple[LifecycleEvent, ...]],
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> None:
        super().__init__(
            provider_id=f"snapshot:{snapshot_id}",
            category=LifecycleProviderCategory.INTERNAL_SYSTEM,
        )
        self._snapshot_id = snapshot_id
        self._source_provider_id = source_provider_id
        self._as_of: TemporalPoint | None = _temporal_point(as_of, "as_of")
        self._events: dict[str, tuple[LifecycleEvent, ...]] = {
            str(k): tuple(v) for k, v in sorted(events_by_instrument.items())
        }
        canonical = json.dumps(
            {
                "snapshot_id": self._snapshot_id,
                "source_provider_id": self._source_provider_id,
                "as_of": self._as_of.isoformat() if self._as_of is not None else None,
                "instruments": {
                    inst: [event_fingerprint(ev) for ev in evs]
                    for inst, evs in self._events.items()
                },
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        self._fingerprint = sha256(canonical.encode("utf-8")).hexdigest()

    @property
    def snapshot_id(self) -> str:
        return self._snapshot_id

    @property
    def source_provider_id(self) -> str:
        return self._source_provider_id

    @property
    def as_of(self) -> TemporalPoint | None:
        return self._as_of

    @property
    def fingerprint(self) -> str:
        return self._fingerprint

    def list_instruments(self) -> tuple[str, ...]:
        return tuple(sorted(self._events.keys()))

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return filter_events_window(
            self._events.get(str(instrument_id), ()),
            start=start,
            end=end,
            as_of=as_of,
        )

    def get_historical_events(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return self.get_events(instrument_id, start=start, end=end, as_of=as_of)


def capture_adapter_snapshot(
    provider: LifecycleEventProvider,
    instrument_ids: Iterable[str],
    *,
    snapshot_id: str,
    as_of: date | datetime | UTCTimestamp | None = None,
    start: date | datetime | UTCTimestamp | None = None,
    end: date | datetime | UTCTimestamp | None = None,
) -> LifecycleAdapterSnapshot:
    """Capture an immutable fingerprinted snapshot from any :class:`LifecycleEventProvider`."""
    if not isinstance(provider, LifecycleEventProvider):
        raise TypeError("provider must satisfy LifecycleEventProvider")
    captured: dict[str, tuple[LifecycleEvent, ...]] = {}
    for inst_id in sorted({str(i) for i in instrument_ids}):
        captured[inst_id] = tuple(
            provider.get_events(inst_id, start=start, end=end, as_of=as_of)
        )
    return LifecycleAdapterSnapshot(
        snapshot_id=snapshot_id,
        source_provider_id=provider.provider_id,
        events_by_instrument=captured,
        as_of=as_of,
    )
