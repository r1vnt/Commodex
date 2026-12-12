"""Organised market conventions: operational rules are supplied and versioned.

Freight observations, water entitlements and weather periods remain separate
from physical delivery. Electricity and natural gas export their existing
market-specific gate interfaces. No official market rules are bundled here.
"""

from ..physical_markets.base import PhysicalMarketRegistry
from . import electricity, freight, natural_gas, water, weather

__all__ = (
    "PhysicalMarketRegistry",
    "electricity",
    "freight",
    "natural_gas",
    "water",
    "weather",
)
