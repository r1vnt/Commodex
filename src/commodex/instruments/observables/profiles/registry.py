"""Immutable, caller-extensible catalogue of advisory profiles."""
from types import MappingProxyType

from . import agriculture, energy, environmental, metals, other
from .base import ObservableProfile


def build_registry(profiles):
    index = {}
    for item in profiles:
        if not isinstance(item, ObservableProfile):
            raise TypeError("Expected an observable profile")
        if item.profile_id in index:
            raise ValueError(f"Duplicate profile {item.profile_id}")
        index[item.profile_id] = item
    return MappingProxyType(dict(sorted(index.items())))


PROFILES = build_registry(energy.PROFILES + metals.PROFILES + agriculture.PROFILES
                          + environmental.PROFILES + other.PROFILES)


def get_profile(profile_id):
    return PROFILES[profile_id]


def list_profiles(sector=None):
    return tuple(p for p in PROFILES.values() if sector is None or p.sector == sector)
