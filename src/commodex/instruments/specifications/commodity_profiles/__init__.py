"""Commodity-specific specification schemas, validators, and composition templates."""

from .agriculture import AGRICULTURE_PROFILES
from .base import (
    CommodityProfile,
    ProfileAttributeRequirement,
    ProfileValidationIssue,
    ProfileValidationResult,
)
from .energy import ENERGY_PROFILES
from .environmental import ENVIRONMENTAL_PROFILES
from .freight import FREIGHT_PROFILES
from .metals import METALS_PROFILES
from .other import OTHER_PROFILES
from .registry import (
    CommodityProfileRegistry,
    DEFAULT_COMMODITY_PROFILE_REGISTRY,
    get_commodity_profile,
    list_commodity_profiles,
    register_commodity_profile,
)

ALL_COMMODITY_PROFILES: tuple[CommodityProfile, ...] = (
    *ENERGY_PROFILES,
    *METALS_PROFILES,
    *AGRICULTURE_PROFILES,
    *ENVIRONMENTAL_PROFILES,
    *FREIGHT_PROFILES,
    *OTHER_PROFILES,
)

for _profile in ALL_COMMODITY_PROFILES:
    if not DEFAULT_COMMODITY_PROFILE_REGISTRY.contains(_profile.profile_id):
        DEFAULT_COMMODITY_PROFILE_REGISTRY.register(_profile)

__all__ = [
    "AGRICULTURE_PROFILES",
    "ALL_COMMODITY_PROFILES",
    "CommodityProfile",
    "CommodityProfileRegistry",
    "DEFAULT_COMMODITY_PROFILE_REGISTRY",
    "ENERGY_PROFILES",
    "ENVIRONMENTAL_PROFILES",
    "FREIGHT_PROFILES",
    "METALS_PROFILES",
    "OTHER_PROFILES",
    "ProfileAttributeRequirement",
    "ProfileValidationIssue",
    "ProfileValidationResult",
    "get_commodity_profile",
    "list_commodity_profiles",
    "register_commodity_profile",
]
