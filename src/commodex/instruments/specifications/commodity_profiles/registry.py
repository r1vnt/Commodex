"""Thread-safe registry for reusable commodity profile schemas."""

from __future__ import annotations

from collections.abc import Iterable
from threading import RLock

from ..base import ProductSpecification
from ..enums import CommoditySector, SettlementType
from ..identifiers import _text
from .base import CommodityProfile, ProfileValidationResult

__all__ = [
    "CommodityProfileRegistry",
    "DEFAULT_COMMODITY_PROFILE_REGISTRY",
    "get_commodity_profile",
    "list_commodity_profiles",
    "register_commodity_profile",
]


class CommodityProfileRegistry:
    """Registry indexing commodity specification profiles by profile_id and family."""

    def __init__(self, profiles: Iterable[CommodityProfile] = ()) -> None:
        self._lock = RLock()
        self._by_id: dict[str, CommodityProfile] = {}
        self._by_family: dict[str, CommodityProfile] = {}
        for p in profiles:
            self.register(p)

    def register(self, profile: CommodityProfile, *, overwrite: bool = False) -> None:
        if not isinstance(profile, CommodityProfile):
            raise TypeError("Expected a CommodityProfile")
        with self._lock:
            if not overwrite and profile.profile_id in self._by_id:
                raise ValueError(f"Commodity profile {profile.profile_id!r} is already registered")
            self._by_id[profile.profile_id] = profile
            self._by_family[profile.commodity_family] = profile

    def get(self, profile_id_or_family: str) -> CommodityProfile:
        key = _text(profile_id_or_family, "profile_id")
        with self._lock:
            prof = self._by_id.get(key.upper()) or self._by_family.get(key.lower())
            if prof is None:
                raise KeyError(f"Unknown commodity profile {key!r}")
            return prof

    def contains(self, profile_id_or_family: str) -> bool:
        key = _text(profile_id_or_family, "profile_id")
        with self._lock:
            return key.upper() in self._by_id or key.lower() in self._by_family

    def list_profiles(self, *, sector: CommoditySector | str | None = None) -> tuple[CommodityProfile, ...]:
        target = CommoditySector(sector) if sector is not None else None
        with self._lock:
            items = list(self._by_id.values())
            if target is not None:
                items = [p for p in items if p.sector is target]
            return tuple(sorted(items, key=lambda p: p.profile_id))

    def validate_specification(
        self,
        profile_id_or_family: str,
        spec: ProductSpecification,
        *,
        settlement_type: SettlementType | str | None = None,
        raise_on_error: bool = True,
    ) -> ProfileValidationResult:
        return self.get(profile_id_or_family).validate_specification(
            spec,
            settlement_type=settlement_type,
            raise_on_error=raise_on_error,
        )


DEFAULT_COMMODITY_PROFILE_REGISTRY = CommodityProfileRegistry()


def register_commodity_profile(profile: CommodityProfile, *, overwrite: bool = False) -> None:
    DEFAULT_COMMODITY_PROFILE_REGISTRY.register(profile, overwrite=overwrite)


def get_commodity_profile(profile_id_or_family: str) -> CommodityProfile:
    return DEFAULT_COMMODITY_PROFILE_REGISTRY.get(profile_id_or_family)


def list_commodity_profiles(*, sector: CommoditySector | str | None = None) -> tuple[CommodityProfile, ...]:
    return DEFAULT_COMMODITY_PROFILE_REGISTRY.list_profiles(sector=sector)
