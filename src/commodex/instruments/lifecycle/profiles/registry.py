"""Thread-safe registry for instrument, commodity, and composed lifecycle profiles (Section 24)."""

from __future__ import annotations

from collections.abc import Iterable
from threading import RLock

from ....core.conventions.settlement.enums import SettlementMethod
from .base import (
    CommodityLifecycleProfile,
    InstrumentLifecycleProfile,
    LifecycleProfile,
    ProfileAxis,
)
from .commodities import ALL_COMMODITY_LIFECYCLE_PROFILES
from .composition import ComposedLifecycleProfile, compose_lifecycle_profile
from .instruments import ALL_INSTRUMENT_LIFECYCLE_PROFILES

__all__ = (
    "LifecycleProfileRegistry",
    "build_default_lifecycle_profile_registry",
    "DEFAULT_LIFECYCLE_PROFILE_REGISTRY",
)


class LifecycleProfileRegistry:
    """Thread-safe registry storing reusable instrument, commodity, and composed lifecycle profiles."""

    def __init__(self, profiles: Iterable[LifecycleProfile] = ()) -> None:
        self._lock = RLock()
        self._profiles: dict[str, LifecycleProfile] = {}
        for profile in profiles:
            self.register(profile)

    def register(self, profile: LifecycleProfile, *, replace: bool = False) -> None:
        if not isinstance(profile, LifecycleProfile):
            raise TypeError("profile must be a LifecycleProfile")
        with self._lock:
            if not replace and profile.profile_id in self._profiles:
                raise ValueError(f"Lifecycle profile {profile.profile_id!r} is already registered")
            self._profiles[profile.profile_id] = profile

    def unregister(self, profile_id: str) -> None:
        with self._lock:
            if profile_id not in self._profiles:
                raise KeyError(f"Unknown lifecycle profile {profile_id!r}")
            del self._profiles[profile_id]

    def contains(self, profile_id: str) -> bool:
        with self._lock:
            return profile_id in self._profiles

    def get(self, profile_id: str) -> LifecycleProfile:
        with self._lock:
            try:
                return self._profiles[profile_id]
            except KeyError as exc:
                raise KeyError(f"Unknown lifecycle profile {profile_id!r}") from exc

    def get_instrument_profile(self, profile_id: str) -> InstrumentLifecycleProfile:
        prof = self.get(profile_id)
        if not isinstance(prof, InstrumentLifecycleProfile):
            raise TypeError(f"Profile {profile_id!r} is not an InstrumentLifecycleProfile")
        return prof

    def get_commodity_profile(self, profile_id: str) -> CommodityLifecycleProfile:
        prof = self.get(profile_id)
        if not isinstance(prof, CommodityLifecycleProfile):
            raise TypeError(f"Profile {profile_id!r} is not a CommodityLifecycleProfile")
        return prof

    def list_profiles(self, *, axis: ProfileAxis | str | None = None) -> tuple[str, ...]:
        target = ProfileAxis(axis) if axis is not None else None
        with self._lock:
            return tuple(
                sorted(
                    pid
                    for pid, prof in self._profiles.items()
                    if target is None or prof.axis is target
                )
            )

    def list_instrument_profiles(self) -> tuple[str, ...]:
        return self.list_profiles(axis=ProfileAxis.INSTRUMENT)

    def list_commodity_profiles(self) -> tuple[str, ...]:
        return self.list_profiles(axis=ProfileAxis.COMMODITY)

    def compose_by_id(
        self,
        instrument_profile_id: str,
        commodity_profile_id: str | None = None,
        *,
        settlement_method: SettlementMethod | str | None = None,
        profile_id: str | None = None,
        register_result: bool = False,
    ) -> ComposedLifecycleProfile:
        """Compose registered instrument and commodity profiles by identifier."""
        inst = self.get_instrument_profile(instrument_profile_id)
        comm = (
            self.get_commodity_profile(commodity_profile_id)
            if commodity_profile_id is not None
            else None
        )
        composed = compose_lifecycle_profile(
            inst,
            comm,
            profile_id=profile_id,
            settlement_method=settlement_method,
        )
        if register_result:
            self.register(composed, replace=True)
        return composed


def build_default_lifecycle_profile_registry() -> LifecycleProfileRegistry:
    """Create a registry populated with all built-in instrument and commodity lifecycle profiles."""
    return LifecycleProfileRegistry(
        (*ALL_INSTRUMENT_LIFECYCLE_PROFILES, *ALL_COMMODITY_LIFECYCLE_PROFILES)
    )


DEFAULT_LIFECYCLE_PROFILE_REGISTRY = build_default_lifecycle_profile_registry()
