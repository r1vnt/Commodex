"""Versioned strategy inventory; snapshots and schedules are immutable publications."""

from dataclasses import dataclass
from threading import RLock

from ..lifecycle.types import instant
from .exceptions import InvalidRollSpecification, RollInformationLeakError
from .types import RollSchedule, RollStrategySpec, roll_hash


@dataclass(frozen=True, slots=True)
class RollRegistrySnapshot:
    strategies: tuple[RollStrategySpec, ...] = ()
    schedules: tuple[RollSchedule, ...] = ()

    def __post_init__(self):
        for name, key, cls in (
            ("strategies", lambda s: (s.strategy_id, s.version), RollStrategySpec),
            ("schedules", lambda s: (s.schedule_id, s.revision), RollSchedule),
        ):
            values = tuple(getattr(self, name))
            if any(not isinstance(v, cls) for v in values):
                raise TypeError("Incorrect rolling registry record type.")
            if len({key(v) for v in values}) != len(values):
                raise InvalidRollSpecification("Duplicate strategy/schedule version.")
            object.__setattr__(self, name, values)
        histories = {}
        for schedule in self.schedules:
            histories.setdefault(schedule.schedule_id, []).append(schedule)
        for history in histories.values():
            history.sort(key=lambda schedule: schedule.revision)
            for index, schedule in enumerate(history):
                if schedule.revision != index + 1:
                    raise InvalidRollSpecification(
                        "Schedule revision history is incomplete."
                    )
                if index == 0:
                    if schedule.supersedes is not None:
                        raise InvalidRollSpecification(
                            "Original schedule cannot supersede an unknown revision."
                        )
                    continue
                previous = history[index - 1]
                if (
                    schedule.supersedes != previous.content_hash
                    or schedule.strategy_id != previous.strategy_id
                    or schedule.exposure_basis != previous.exposure_basis
                ):
                    raise InvalidRollSpecification(
                        "Schedule revision is not linked to its preceding immutable plan."
                    )
                if (
                    schedule.as_of < previous.as_of
                    or schedule.recorded_at is None
                    or previous.recorded_at is not None
                    and schedule.recorded_at < previous.recorded_at
                ):
                    raise RollInformationLeakError(
                        "Schedule amendment availability precedes the original plan."
                    )

    def registry_hash(self):
        return roll_hash(self)


class RollStrategyRegistry:
    def __init__(self, snapshot=None):
        self._snapshot = RollRegistrySnapshot() if snapshot is None else snapshot
        if not isinstance(self._snapshot, RollRegistrySnapshot):
            raise TypeError("Expected RollRegistrySnapshot.")
        self._lock, self._frozen = RLock(), False

    def snapshot(self):
        with self._lock:
            return self._snapshot

    def register_many(self, *, strategies=(), schedules=()):
        with self._lock:
            if self._frozen:
                raise InvalidRollSpecification("Roll registry is frozen.")
            old = self._snapshot
            self._snapshot = RollRegistrySnapshot(
                old.strategies + tuple(strategies), old.schedules + tuple(schedules)
            )
            return self._snapshot

    def freeze(self):
        with self._lock:
            self._frozen = True

    def is_frozen(self):
        with self._lock:
            return self._frozen

    def clone(self):
        return RollStrategyRegistry(self.snapshot())

    def registry_hash(self):
        return self.snapshot().registry_hash()


DEFAULT_ROLL_REGISTRY = RollStrategyRegistry()


def _snapshot(registry):
    registry = DEFAULT_ROLL_REGISTRY if registry is None else registry
    return (
        registry.snapshot() if isinstance(registry, RollStrategyRegistry) else registry
    )


def register_roll_strategy(strategy, *, registry=None):
    (DEFAULT_ROLL_REGISTRY if registry is None else registry).register_many(
        strategies=(strategy,)
    )
    return strategy


def list_roll_strategies(*, registry=None):
    return _snapshot(registry).strategies


def get_roll_strategy(strategy_id, *, as_of, on_date, registry=None, version=None):
    as_of = instant(as_of)
    records = [
        s
        for s in _snapshot(registry).strategies
        if s.strategy_id == strategy_id
        and (version is None or s.version == version)
        and s.effective_from <= on_date
        and (s.effective_to is None or on_date < s.effective_to)
        and s.published_at is not None
        and s.recorded_at is not None
        and max(s.published_at, s.recorded_at) <= as_of
    ]
    if not records:
        raise InvalidRollSpecification("No historically available roll strategy.")
    records.sort(key=lambda s: (s.published_at, s.recorded_at))
    if len(records) > 1 and (records[-1].published_at, records[-1].recorded_at) == (
        records[-2].published_at,
        records[-2].recorded_at,
    ):
        raise InvalidRollSpecification("Conflicting strategy versions.")
    return records[-1]


def get_roll_schedule_as_of(schedule_id, as_of, *, registry=None):
    as_of = instant(as_of)
    records = [
        s
        for s in _snapshot(registry).schedules
        if s.schedule_id == schedule_id
        and s.as_of <= as_of
        and s.recorded_at is not None
        and s.recorded_at <= as_of
    ]
    if not records:
        raise InvalidRollSpecification("No historically available roll schedule.")
    return max(records, key=lambda s: (s.as_of, s.recorded_at, s.revision))


def reconstruct_roll_schedule(schedule_id, as_of, **kwargs):
    return get_roll_schedule_as_of(schedule_id, as_of, **kwargs)


class RollExtensionRegistry:
    """Trusted in-process callbacks with explicit version IDs; never loaded from JSON."""

    def __init__(self):
        self._callbacks = {}

    def register(self, identifier, callback):
        if (
            type(identifier) is not str
            or "@" not in identifier
            or not callable(callback)
        ):
            raise InvalidRollSpecification(
                "Extensions require name@version and a callable."
            )
        if identifier in self._callbacks:
            raise InvalidRollSpecification("Duplicate roll extension.")
        self._callbacks[identifier] = callback

    def evaluate(self, identifier, *args):
        if identifier not in self._callbacks:
            raise InvalidRollSpecification("Unregistered deterministic roll extension.")
        return self._callbacks[identifier](*args)
