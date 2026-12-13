"""Thread-safe registry for instrument profiles and two-axis profile composition."""

from __future__ import annotations

from collections.abc import Iterable
from threading import RLock

from ..commodity_profiles.base import CommodityProfile
from ..commodity_profiles.registry import get_commodity_profile
from ..identifiers import _text
from .base import ComposedSpecificationProfile, InstrumentProfile

__all__ = [
    "DEFAULT_INSTRUMENT_PROFILE_REGISTRY",
    "InstrumentProfileRegistry",
    "compose_profiles",
    "get_instrument_profile",
    "list_instrument_profiles",
    "register_instrument_profile",
]


class InstrumentProfileRegistry:
    """Registry indexing instrument profiles by profile_id and instrument_family."""

    def __init__(self, profiles: Iterable[InstrumentProfile] = ()) -> None:
        self._lock = RLock()
        self._by_id: dict[str, InstrumentProfile] = {}
        self._by_family: dict[str, InstrumentProfile] = {}
        for p in profiles:
            self.register(p)

    def register(self, profile: InstrumentProfile, *, overwrite: bool = False) -> None:
        if not isinstance(profile, InstrumentProfile):
            raise TypeError("Expected an InstrumentProfile")
        with self._lock:
            if not overwrite and profile.profile_id in self._by_id:
                raise ValueError(f"Instrument profile {profile.profile_id!r} is already registered")
            self._by_id[profile.profile_id] = profile
            self._by_family[profile.instrument_family] = profile

    def get(self, profile_id_or_family: str) -> InstrumentProfile:
        key = _text(profile_id_or_family, "profile_id")
        with self._lock:
            prof = self._by_id.get(key.upper()) or self._by_family.get(key.lower())
            if prof is None:
                raise KeyError(f"Unknown instrument profile {key!r}")
            return prof

    def contains(self, profile_id_or_family: str) -> bool:
        key = _text(profile_id_or_family, "profile_id")
        with self._lock:
            return key.upper() in self._by_id or key.lower() in self._by_family

    def list_profiles(self) -> tuple[InstrumentProfile, ...]:
        with self._lock:
            return tuple(sorted(self._by_id.values(), key=lambda p: p.profile_id))


DEFAULT_INSTRUMENT_PROFILE_REGISTRY = InstrumentProfileRegistry()


def register_instrument_profile(profile: InstrumentProfile, *, overwrite: bool = False) -> None:
    DEFAULT_INSTRUMENT_PROFILE_REGISTRY.register(profile, overwrite=overwrite)


def get_instrument_profile(profile_id_or_family: str) -> InstrumentProfile:
    return DEFAULT_INSTRUMENT_PROFILE_REGISTRY.get(profile_id_or_family)


def list_instrument_profiles() -> tuple[InstrumentProfile, ...]:
    return DEFAULT_INSTRUMENT_PROFILE_REGISTRY.list_profiles()


def compose_profiles(
    commodity: CommodityProfile | str,
    instrument: InstrumentProfile | str,
) -> ComposedSpecificationProfile:
    """Resolve and compose a commodity profile and an instrument profile into one validated pair."""
    c_prof = commodity if isinstance(commodity, CommodityProfile) else get_commodity_profile(commodity)
    i_prof = instrument if isinstance(instrument, InstrumentProfile) else get_instrument_profile(instrument)
    return ComposedSpecificationProfile(c_prof, i_prof)
