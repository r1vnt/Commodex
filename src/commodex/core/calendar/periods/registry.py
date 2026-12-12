from dataclasses import dataclass
from threading import RLock

from ..lifecycle.types import instant
from .exceptions import *
from .types import (
    DeliveryProfile,
    OperationalYearDefinition,
    PricingPeriodProfile,
    period_hash,
)


def visible(record, as_of):
    return (
        record.published_at is not None
        and record.recorded_at is not None
        and record.published_at <= as_of
        and (
            getattr(record, "knowledge_basis", "system") == "public"
            or record.recorded_at <= as_of
        )
    )


def select_definition(records, key, *, as_of, on_date, version=None):
    as_of = instant(as_of)
    candidates = [
        r
        for r in records
        if (getattr(r, "profile_id", None) or getattr(r, "definition_id", None)) == key
        and (version is None or r.version == version)
        and r.effective_from <= on_date
        and (r.effective_to is None or on_date < r.effective_to)
        and visible(r, as_of)
    ]
    if not candidates:
        raise MissingHistoricalProfileError(
            f"No historically available definition for {key}."
        )
    candidates.sort(key=lambda r: (r.published_at, r.recorded_at))
    if len(candidates) > 1 and (
        candidates[-1].published_at,
        candidates[-1].recorded_at,
    ) == (candidates[-2].published_at, candidates[-2].recorded_at):
        raise ConflictingPeriodProfileError(
            "Definition amendments have ambiguous precedence."
        )
    return candidates[-1]


@dataclass(frozen=True, slots=True)
class PeriodRegistrySnapshot:
    profiles: tuple[PricingPeriodProfile, ...] = ()
    delivery_profiles: tuple[DeliveryProfile, ...] = ()
    operational_years: tuple[OperationalYearDefinition, ...] = ()

    def __post_init__(self):
        for name, cls in (
            ("profiles", PricingPeriodProfile),
            ("delivery_profiles", DeliveryProfile),
            ("operational_years", OperationalYearDefinition),
        ):
            values = tuple(getattr(self, name))
            object.__setattr__(self, name, values)
            if any(not isinstance(v, cls) for v in values):
                raise TypeError("Incorrect period registry record type.")
            ids = [
                (
                    getattr(v, "profile_id", None) or getattr(v, "definition_id", None),
                    v.version,
                )
                for v in values
            ]
            if len(ids) != len(set(ids)):
                raise ConflictingPeriodProfileError(
                    "Duplicate period definition version."
                )

    def registry_hash(self):
        return period_hash(self)

    def get_profile(self, key, **options):
        return select_definition(self.profiles, key, **options)

    def get_delivery_profile(self, key, **options):
        return select_definition(self.delivery_profiles, key, **options)


class PeriodRegistry:
    def __init__(self, snapshot=None):
        self._snapshot = PeriodRegistrySnapshot() if snapshot is None else snapshot
        if not isinstance(self._snapshot, PeriodRegistrySnapshot):
            raise TypeError("Expected PeriodRegistrySnapshot.")
        self._lock = RLock()
        self._frozen = False

    def snapshot(self):
        with self._lock:
            return self._snapshot

    def register_many(self, *, profiles=(), delivery_profiles=(), operational_years=()):
        with self._lock:
            if self._frozen:
                raise InvalidPeriodProfileError("Period registry is frozen.")
            old = self._snapshot
            self._snapshot = PeriodRegistrySnapshot(
                old.profiles + tuple(profiles),
                old.delivery_profiles + tuple(delivery_profiles),
                old.operational_years + tuple(operational_years),
            )
            return self._snapshot

    def freeze(self):
        with self._lock:
            self._frozen = True

    def is_frozen(self):
        with self._lock:
            return self._frozen

    def clone(self):
        return PeriodRegistry(self.snapshot())

    def registry_hash(self):
        return self.snapshot().registry_hash()


DEFAULT_PERIOD_REGISTRY = PeriodRegistry()


def snapshot(registry=None):
    registry = DEFAULT_PERIOD_REGISTRY if registry is None else registry
    if isinstance(registry, PeriodRegistry):
        return registry.snapshot()
    if not isinstance(registry, PeriodRegistrySnapshot):
        raise TypeError("Expected a period registry or snapshot.")
    return registry


def register_pricing_period_profile(profile, *, registry=None):
    (DEFAULT_PERIOD_REGISTRY if registry is None else registry).register_many(
        profiles=(profile,)
    )
    return profile


def get_pricing_period_profile(
    profile_id, *, as_of, on_date, registry=None, version=None
):
    return snapshot(registry).get_profile(
        profile_id, as_of=as_of, on_date=on_date, version=version
    )


def list_pricing_period_profiles(*, registry=None):
    return snapshot(registry).profiles
