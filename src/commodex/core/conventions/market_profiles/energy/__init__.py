"""Energy sector market convention profile templates."""

from __future__ import annotations

from .coal import coal_profile
from .crude_oil import crude_oil_profile
from .hydrogen import hydrogen_profile
from .lng import lng_profile
from .natural_gas import natural_gas_profile
from .nuclear import nuclear_profile
from .power import power_profile
from .refined_products import refined_products_profile

__all__ = [
    "coal_profile",
    "crude_oil_profile",
    "hydrogen_profile",
    "lng_profile",
    "natural_gas_profile",
    "nuclear_profile",
    "power_profile",
    "refined_products_profile",
]
