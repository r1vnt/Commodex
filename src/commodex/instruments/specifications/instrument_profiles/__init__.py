"""Instrument structure profiles and two-axis (commodity x instrument) composition."""

from .base import (
    ALL_MARKETS,
    ComposedSpecificationProfile,
    ComposedValidationResult,
    InstrumentAttributeRequirement,
    InstrumentProfile,
    check_profile_compatibility,
    compose_product_specification,
)
from .basket import BASKET_PROFILE
from .capacity import CAPACITY_PROFILE
from .entitlement import ENTITLEMENT_PROFILE
from .forward import FORWARD_PROFILE
from .freight import FREIGHT_INSTRUMENT_PROFILE
from .future import FUTURE_PROFILE
from .option import OPTION_PROFILE
from .physical import PHYSICAL_PROFILE
from .registry import (
    DEFAULT_INSTRUMENT_PROFILE_REGISTRY,
    InstrumentProfileRegistry,
    compose_profiles,
    get_instrument_profile,
    list_instrument_profiles,
    register_instrument_profile,
)
from .spot import SPOT_PROFILE
from .spread import SPREAD_PROFILE
from .storage import STORAGE_PROFILE
from .structured import STRUCTURED_PROFILE
from .swap import SWAP_PROFILE
from .weather import WEATHER_INSTRUMENT_PROFILE

ALL_INSTRUMENT_PROFILES: tuple[InstrumentProfile, ...] = (
    SPOT_PROFILE,
    FORWARD_PROFILE,
    FUTURE_PROFILE,
    SWAP_PROFILE,
    OPTION_PROFILE,
    SPREAD_PROFILE,
    BASKET_PROFILE,
    PHYSICAL_PROFILE,
    STRUCTURED_PROFILE,
    CAPACITY_PROFILE,
    STORAGE_PROFILE,
    FREIGHT_INSTRUMENT_PROFILE,
    WEATHER_INSTRUMENT_PROFILE,
    ENTITLEMENT_PROFILE,
)

for _profile in ALL_INSTRUMENT_PROFILES:
    if not DEFAULT_INSTRUMENT_PROFILE_REGISTRY.contains(_profile.profile_id):
        DEFAULT_INSTRUMENT_PROFILE_REGISTRY.register(_profile)

__all__ = [
    "ALL_INSTRUMENT_PROFILES",
    "ALL_MARKETS",
    "BASKET_PROFILE",
    "CAPACITY_PROFILE",
    "ComposedSpecificationProfile",
    "ComposedValidationResult",
    "DEFAULT_INSTRUMENT_PROFILE_REGISTRY",
    "ENTITLEMENT_PROFILE",
    "FORWARD_PROFILE",
    "FREIGHT_INSTRUMENT_PROFILE",
    "FUTURE_PROFILE",
    "InstrumentAttributeRequirement",
    "InstrumentProfile",
    "InstrumentProfileRegistry",
    "OPTION_PROFILE",
    "PHYSICAL_PROFILE",
    "SPOT_PROFILE",
    "SPREAD_PROFILE",
    "STORAGE_PROFILE",
    "STRUCTURED_PROFILE",
    "SWAP_PROFILE",
    "WEATHER_INSTRUMENT_PROFILE",
    "check_profile_compatibility",
    "compose_product_specification",
    "compose_profiles",
    "get_instrument_profile",
    "list_instrument_profiles",
    "register_instrument_profile",
]
