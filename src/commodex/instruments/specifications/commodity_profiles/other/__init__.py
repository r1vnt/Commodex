"""Other commodity specification profiles (chemicals, forestry, weather, water, seafood, gemstones)."""

from .chemicals import CHEMICALS_PROFILE
from .forestry import FORESTRY_PROFILE
from .gemstones import GEMSTONES_PROFILE
from .petrochemicals import PETROCHEMICALS_PROFILE
from .seafood import SEAFOOD_PROFILE
from .water import WATER_PROFILE
from .weather import WEATHER_PROFILE

OTHER_PROFILES = (
    CHEMICALS_PROFILE,
    PETROCHEMICALS_PROFILE,
    FORESTRY_PROFILE,
    WEATHER_PROFILE,
    WATER_PROFILE,
    SEAFOOD_PROFILE,
    GEMSTONES_PROFILE,
)

__all__ = [
    "CHEMICALS_PROFILE",
    "FORESTRY_PROFILE",
    "GEMSTONES_PROFILE",
    "OTHER_PROFILES",
    "PETROCHEMICALS_PROFILE",
    "SEAFOOD_PROFILE",
    "WATER_PROFILE",
    "WEATHER_PROFILE",
]
