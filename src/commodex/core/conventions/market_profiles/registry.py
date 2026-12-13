"""Thread-safe registry for builtin template and user-supplied market convention profiles."""

from __future__ import annotations

from collections.abc import Iterable
from threading import RLock
from typing import Any

from .agriculture import (
    dairy_profile,
    fertilisers_profile,
    grains_profile,
    livestock_profile,
    oilseeds_profile,
    softs_profile,
    wool_profile,
)
from .base import MarketConventionProfile, MarketSector
from .energy import (
    coal_profile,
    crude_oil_profile,
    hydrogen_profile,
    lng_profile,
    natural_gas_profile,
    nuclear_profile,
    power_profile,
    refined_products_profile,
)
from .environmental import (
    carbon_allowances_profile,
    carbon_offsets_profile,
    renewable_certificates_profile,
    renewable_fuels_profile,
)
from .metals import (
    base_metals_profile,
    concentrates_profile,
    critical_minerals_profile,
    ferrous_metals_profile,
    minor_metals_profile,
    precious_metals_profile,
    scrap_metals_profile,
)
from .other import (
    chemicals_profile,
    forestry_profile,
    freight_profile,
    gemstones_profile,
    seafood_profile,
    water_profile,
    weather_profile,
)

__all__ = [
    "DEFAULT_MARKET_PROFILE_REGISTRY",
    "MarketProfileRegistry",
    "default_template_profiles",
]


def _key(profile_id: str) -> str:
    if not isinstance(profile_id, str) or not profile_id.strip():
        raise ValueError("profile_id must be a non-empty string")
    return profile_id.strip().upper()


def default_template_profiles() -> tuple[MarketConventionProfile, ...]:
    """Instantiate all illustrative sector template profiles."""
    return (
        # Energy
        crude_oil_profile(),
        refined_products_profile(),
        natural_gas_profile(),
        lng_profile(),
        power_profile(),
        coal_profile(),
        nuclear_profile(),
        hydrogen_profile(),
        # Metals
        precious_metals_profile(),
        base_metals_profile(),
        ferrous_metals_profile(),
        minor_metals_profile(),
        concentrates_profile(),
        critical_minerals_profile(),
        scrap_metals_profile(),
        # Agriculture
        grains_profile(),
        oilseeds_profile(),
        softs_profile(),
        livestock_profile(),
        dairy_profile(),
        fertilisers_profile(),
        wool_profile(),
        # Environmental
        carbon_allowances_profile(),
        carbon_offsets_profile(),
        renewable_certificates_profile(),
        renewable_fuels_profile(),
        # Other
        freight_profile(),
        weather_profile(),
        water_profile(),
        chemicals_profile(),
        forestry_profile(),
        seafood_profile(),
        gemstones_profile(),
    )


class MarketProfileRegistry:
    """Thread-safe registry for template and user-defined :class:`MarketConventionProfile` objects."""

    def __init__(self, profiles: Iterable[MarketConventionProfile] = ()) -> None:
        self._lock = RLock()
        self._profiles: dict[str, MarketConventionProfile] = {}
        for profile in profiles:
            self.register(profile)

    def register(
        self,
        profile: MarketConventionProfile,
        *,
        overwrite: bool = False,
    ) -> None:
        if not isinstance(profile, MarketConventionProfile):
            raise TypeError("profile must be a MarketConventionProfile")
        key = _key(profile.profile_id)
        with self._lock:
            if not overwrite and key in self._profiles:
                raise ValueError(f"Duplicate market profile {profile.profile_id!r}")
            self._profiles[key] = profile

    def get(self, profile_id: str) -> MarketConventionProfile:
        key = _key(profile_id)
        with self._lock:
            try:
                return self._profiles[key]
            except KeyError:
                raise KeyError(f"Unknown market profile {profile_id!r}") from None

    resolve = get

    def has(self, profile_id: str) -> bool:
        with self._lock:
            return _key(profile_id) in self._profiles

    def derive(
        self,
        base_profile_id: str,
        *,
        profile_id: str,
        register: bool = False,
        **overrides: Any,
    ) -> MarketConventionProfile:
        """Clone an existing profile with user overrides and optionally register it."""
        base = self.get(base_profile_id)
        derived = base.with_overrides(profile_id=profile_id, **overrides)
        if register:
            self.register(derived)
        return derived

    def list_profiles(
        self,
        *,
        sector: MarketSector | str | None = None,
        commodity_id: str | None = None,
    ) -> tuple[MarketConventionProfile, ...]:
        target_sector = MarketSector(sector) if sector is not None else None
        target_commodity = commodity_id.strip().upper() if commodity_id is not None else None
        with self._lock:
            items = list(self._profiles.values())
        filtered = [
            p
            for p in items
            if (target_sector is None or p.sector is target_sector)
            and (target_commodity is None or p.commodity_id.upper() == target_commodity)
        ]
        return tuple(sorted(filtered, key=lambda p: p.profile_id))

    def __len__(self) -> int:
        with self._lock:
            return len(self._profiles)


DEFAULT_MARKET_PROFILE_REGISTRY = MarketProfileRegistry(default_template_profiles())
