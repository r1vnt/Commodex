"""Thread-safe lifecycle registry with immutable snapshots and provider sockets (Section 28)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from threading import RLock

from .adapters.custom import LifecycleProviderRegistry
from .base import BaseLifecycle
from .exceptions import LifecycleError
from .profiles.base import LifecycleProfile
from .profiles.registry import LifecycleProfileRegistry, build_default_lifecycle_profile_registry
from .types import LifecycleSchedule, LifecycleSnapshot

__all__ = (
    "LifecycleRegistrySnapshot",
    "LifecycleRegistry",
)


@dataclass(frozen=True, slots=True)
class LifecycleRegistrySnapshot:
    """Immutable point-in-time copy of registered lifecycles and schedules."""

    lifecycles: tuple[BaseLifecycle, ...]
    schedules: tuple[LifecycleSchedule, ...]
    snapshots: tuple[LifecycleSnapshot, ...]


class LifecycleRegistry:
    """Thread-safe central registry for instrument lifecycles, schedules, profiles, and external providers."""

    def __init__(
        self,
        *,
        profile_registry: LifecycleProfileRegistry | None = None,
        provider_registry: LifecycleProviderRegistry | None = None,
    ) -> None:
        self._lock = RLock()
        self._lifecycles: dict[str, BaseLifecycle] = {}
        self._by_instrument: dict[str, str] = {}
        self._schedules: dict[str, LifecycleSchedule] = {}
        self._snapshots: dict[str, LifecycleSnapshot] = {}
        self._profiles = profile_registry or build_default_lifecycle_profile_registry()
        self._providers = provider_registry or LifecycleProviderRegistry()

    @property
    def profiles(self) -> LifecycleProfileRegistry:
        return self._profiles

    @property
    def providers(self) -> LifecycleProviderRegistry:
        return self._providers

    def register_lifecycle(
        self,
        lifecycle: BaseLifecycle,
        *,
        replace: bool = False,
        validate: bool = True,
    ) -> None:
        if not isinstance(lifecycle, BaseLifecycle):
            raise TypeError("lifecycle must be a BaseLifecycle")
        if validate:
            lifecycle.validate()
        lid = str(lifecycle.lifecycle_id)
        inst = str(lifecycle.instrument_id)
        with self._lock:
            if not replace and lid in self._lifecycles:
                raise LifecycleError(
                    f"Lifecycle {lid!r} is already registered",
                    instrument_id=inst,
                )
            self._lifecycles[lid] = lifecycle
            self._by_instrument[inst] = lid

    def unregister_lifecycle(self, lifecycle_id: str) -> None:
        with self._lock:
            if lifecycle_id not in self._lifecycles:
                raise KeyError(f"Unknown lifecycle_id {lifecycle_id!r}")
            lc = self._lifecycles.pop(lifecycle_id)
            if self._by_instrument.get(str(lc.instrument_id)) == lifecycle_id:
                del self._by_instrument[str(lc.instrument_id)]

    def get_lifecycle(self, lifecycle_id: str) -> BaseLifecycle:
        with self._lock:
            try:
                return self._lifecycles[lifecycle_id]
            except KeyError as exc:
                raise KeyError(f"Unknown lifecycle_id {lifecycle_id!r}") from exc

    def get_by_instrument(self, instrument_id: str) -> BaseLifecycle:
        with self._lock:
            lid = self._by_instrument.get(str(instrument_id))
            if lid is None or lid not in self._lifecycles:
                raise KeyError(f"No lifecycle registered for instrument {str(instrument_id)!r}")
            return self._lifecycles[lid]

    def contains(self, lifecycle_id: str) -> bool:
        with self._lock:
            return lifecycle_id in self._lifecycles

    def list_lifecycles(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._lifecycles.keys()))

    def list_instruments(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._by_instrument.keys()))

    def register_schedule(self, schedule: LifecycleSchedule, *, replace: bool = False) -> None:
        if not isinstance(schedule, LifecycleSchedule):
            raise TypeError("schedule must be a LifecycleSchedule")
        with self._lock:
            if not replace and schedule.schedule_id in self._schedules:
                raise LifecycleError(f"Schedule {schedule.schedule_id!r} is already registered")
            self._schedules[schedule.schedule_id] = schedule

    def get_schedule(self, schedule_id: str) -> LifecycleSchedule:
        with self._lock:
            try:
                return self._schedules[schedule_id]
            except KeyError as exc:
                raise KeyError(f"Unknown schedule_id {schedule_id!r}") from exc

    def register_snapshot(self, snapshot: LifecycleSnapshot, *, replace: bool = False) -> None:
        if not isinstance(snapshot, LifecycleSnapshot):
            raise TypeError("snapshot must be a LifecycleSnapshot")
        with self._lock:
            if not replace and snapshot.snapshot_id in self._snapshots:
                raise LifecycleError(f"Snapshot {snapshot.snapshot_id!r} is already registered")
            self._snapshots[snapshot.snapshot_id] = snapshot

    def get_snapshot(self, snapshot_id: str) -> LifecycleSnapshot:
        with self._lock:
            try:
                return self._snapshots[snapshot_id]
            except KeyError as exc:
                raise KeyError(f"Unknown snapshot_id {snapshot_id!r}") from exc

    def register_profile(self, profile: LifecycleProfile, *, replace: bool = False) -> None:
        self._profiles.register(profile, replace=replace)

    def register_provider(self, provider: object, *, replace: bool = False) -> None:
        self._providers.register_provider(provider, replace=replace)

    def unregister_provider(self, provider_id: str) -> None:
        self._providers.unregister_provider(provider_id)

    def create_snapshot(self) -> LifecycleRegistrySnapshot:
        """Capture an immutable snapshot of all registered lifecycles, schedules, and snapshots."""
        with self._lock:
            return LifecycleRegistrySnapshot(
                lifecycles=tuple(self._lifecycles[k] for k in sorted(self._lifecycles)),
                schedules=tuple(self._schedules[k] for k in sorted(self._schedules)),
                snapshots=tuple(self._snapshots[k] for k in sorted(self._snapshots)),
            )

    def restore_snapshot(self, snapshot: LifecycleRegistrySnapshot) -> None:
        """Atomically restore registry state from an immutable :class:`LifecycleRegistrySnapshot`."""
        if not isinstance(snapshot, LifecycleRegistrySnapshot):
            raise TypeError("snapshot must be a LifecycleRegistrySnapshot")
        with self._lock:
            self._lifecycles = {str(lc.lifecycle_id): lc for lc in snapshot.lifecycles}
            self._by_instrument = {
                str(lc.instrument_id): str(lc.lifecycle_id) for lc in snapshot.lifecycles
            }
            self._schedules = {s.schedule_id: s for s in snapshot.schedules}
            self._snapshots = {sn.snapshot_id: sn for sn in snapshot.snapshots}
