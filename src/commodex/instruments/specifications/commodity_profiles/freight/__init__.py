"""Maritime freight commodity specification profiles."""

from .containers import CONTAINERS_PROFILE
from .dry_bulk import DRY_BULK_PROFILE
from .lng_shipping import LNG_SHIPPING_PROFILE
from .lpg_shipping import LPG_SHIPPING_PROFILE
from .tankers import TANKERS_PROFILE

FREIGHT_PROFILES = (
    DRY_BULK_PROFILE,
    TANKERS_PROFILE,
    CONTAINERS_PROFILE,
    LNG_SHIPPING_PROFILE,
    LPG_SHIPPING_PROFILE,
)

__all__ = [
    "CONTAINERS_PROFILE",
    "DRY_BULK_PROFILE",
    "FREIGHT_PROFILES",
    "LNG_SHIPPING_PROFILE",
    "LPG_SHIPPING_PROFILE",
    "TANKERS_PROFILE",
]
