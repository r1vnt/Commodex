"""Market convention profiles package — thin commodity-specific convention compositions."""

from __future__ import annotations

from . import agriculture, energy, environmental, metals, other
from .base import (
    CapabilitySupport,
    CommodityCapabilityProfile,
    MarketConventionProfile,
    MarketSector,
    compose_market_profile,
    quality_convention_from_sector,
)
from .registry import (
    DEFAULT_MARKET_PROFILE_REGISTRY,
    MarketProfileRegistry,
    default_template_profiles,
)

__all__ = [
    "CapabilitySupport",
    "CommodityCapabilityProfile",
    "DEFAULT_MARKET_PROFILE_REGISTRY",
    "MarketConventionProfile",
    "MarketProfileRegistry",
    "MarketSector",
    "agriculture",
    "compose_market_profile",
    "default_template_profiles",
    "energy",
    "environmental",
    "metals",
    "other",
    "quality_convention_from_sector",
]
