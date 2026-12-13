"""Energy commodity specification profiles."""

from .biofuels import BIOFUELS_PROFILE
from .coal import COAL_PROFILE
from .crude_oil import CRUDE_OIL_PROFILE
from .hydrogen import HYDROGEN_PROFILE
from .lng import LNG_PROFILE
from .lpg import LPG_PROFILE
from .natural_gas import NATURAL_GAS_PROFILE
from .nuclear import NUCLEAR_PROFILE
from .power import POWER_PROFILE
from .refined_products import REFINED_PRODUCTS_PROFILE

ENERGY_PROFILES = (
    CRUDE_OIL_PROFILE,
    REFINED_PRODUCTS_PROFILE,
    NATURAL_GAS_PROFILE,
    LNG_PROFILE,
    LPG_PROFILE,
    POWER_PROFILE,
    COAL_PROFILE,
    HYDROGEN_PROFILE,
    BIOFUELS_PROFILE,
    NUCLEAR_PROFILE,
)

__all__ = [
    "BIOFUELS_PROFILE",
    "COAL_PROFILE",
    "CRUDE_OIL_PROFILE",
    "ENERGY_PROFILES",
    "HYDROGEN_PROFILE",
    "LNG_PROFILE",
    "LPG_PROFILE",
    "NATURAL_GAS_PROFILE",
    "NUCLEAR_PROFILE",
    "POWER_PROFILE",
    "REFINED_PRODUCTS_PROFILE",
]
