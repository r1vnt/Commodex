"""Reusable weather station definitions and registry (Section 24.2).

Station metadata (coordinates, elevation, WMO/ICAO codes, timezone) lives in reusable
definitions referenced by ``station_reference`` instead of being duplicated in every observation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from threading import RLock
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from .types import _exact_decimal, _freeze_meta, _opt_latitude, _opt_longitude, _opt_text

__all__ = (
    "WeatherStationDefinition",
    "WeatherStationRegistry",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WeatherStationDefinition:
    """Reusable immutable meteorological station definition."""

    station_id: str
    name: str
    latitude: Decimal
    longitude: Decimal
    elevation_m: Decimal | None = None
    wmo_code: str | None = None
    icao_code: str | None = None
    country_code: str | None = None
    timezone_name: str | None = None
    network: str | None = None
    is_active: bool = True
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "station_id", _text(self.station_id, "station_id"))
        object.__setattr__(self, "name", _text(self.name, "name"))
        lat = _opt_latitude(self.latitude)
        lon = _opt_longitude(self.longitude)
        assert lat is not None and lon is not None
        object.__setattr__(self, "latitude", lat)
        object.__setattr__(self, "longitude", lon)
        if self.elevation_m is not None:
            object.__setattr__(self, "elevation_m", _exact_decimal(self.elevation_m, "elevation_m"))
        object.__setattr__(self, "wmo_code", _opt_text(self.wmo_code, "wmo_code"))
        object.__setattr__(self, "icao_code", _opt_text(self.icao_code, "icao_code"))
        object.__setattr__(self, "country_code", _opt_text(self.country_code, "country_code"))
        object.__setattr__(self, "timezone_name", _opt_text(self.timezone_name, "timezone_name"))
        object.__setattr__(self, "network", _opt_text(self.network, "network"))
        if not isinstance(self.is_active, bool):
            raise TypeError("is_active must be a bool")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


class WeatherStationRegistry:
    """Thread-safe registry for reusable :class:`WeatherStationDefinition` records."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._stations: dict[str, WeatherStationDefinition] = {}

    def register(self, station: WeatherStationDefinition, *, overwrite: bool = False) -> None:
        if not isinstance(station, WeatherStationDefinition):
            raise TypeError("station must be a WeatherStationDefinition")
        with self._lock:
            if not overwrite and station.station_id in self._stations:
                raise ValueError(f"Weather station {station.station_id!r} is already registered")
            self._stations[station.station_id] = station

    def get(self, station_id: str) -> WeatherStationDefinition:
        key = _text(station_id, "station_id")
        with self._lock:
            if key not in self._stations:
                raise KeyError(f"Unknown weather station {key!r}")
            return self._stations[key]

    def contains(self, station_id: str) -> bool:
        with self._lock:
            return station_id in self._stations

    def list_stations(self, *, active_only: bool = False) -> tuple[WeatherStationDefinition, ...]:
        with self._lock:
            items = [self._stations[k] for k in sorted(self._stations)]
            if active_only:
                items = [s for s in items if s.is_active]
            return tuple(items)
