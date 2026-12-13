"""Metals sector market convention profile templates."""

from __future__ import annotations

from .base import base_metals_profile
from .concentrates import concentrates_profile
from .critical_minerals import critical_minerals_profile
from .ferrous import ferrous_metals_profile
from .minor import minor_metals_profile
from .precious import precious_metals_profile
from .scrap import scrap_metals_profile

__all__ = [
    "base_metals_profile",
    "concentrates_profile",
    "critical_minerals_profile",
    "ferrous_metals_profile",
    "minor_metals_profile",
    "precious_metals_profile",
    "scrap_metals_profile",
]
