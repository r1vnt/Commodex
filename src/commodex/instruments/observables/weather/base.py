"""External weather provider socket and observation registry (Section 24)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from threading import RLock
from typing import Protocol, runtime_checkable

from .enums import WeatherVariable
from .types import WeatherObservation

__all__ = (
    "BaseWeatherObservable",
    "WeatherProviderProtocol",
    "WeatherObservationRegistry",
)


class BaseWeatherObservable(ABC):
    """Abstract base interface for weather observables."""

    @property
    @abstractmethod
    def station_reference(self) -> str:
        """Reusable station identifier."""

    @property
    @abstractmethod
    def variable(self) -> WeatherVariable:
        """Meteorological variable represented."""


@runtime_checkable
class WeatherProviderProtocol(Protocol):
    """Pluggable external provider socket supplying realised or forecast weather observations."""

    @property
    def provider_id(self) -> str: ...

    def get_observations(
        self,
        station_reference: str,
        *,
        variable: WeatherVariable | str,
        start_date: date,
        end_date: date,
    ) -> tuple[WeatherObservation, ...]: ...


class WeatherObservationRegistry:
    """Thread-safe registry for weather observations and external weather providers."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._observations: list[WeatherObservation] = []
        self._providers: list[WeatherProviderProtocol] = []

    def add(self, obs: WeatherObservation) -> None:
        if not isinstance(obs, WeatherObservation):
            raise TypeError("obs must be a WeatherObservation")
        with self._lock:
            self._observations.append(obs)

    def register_provider(self, provider: WeatherProviderProtocol) -> None:
        if not isinstance(provider, WeatherProviderProtocol):
            raise TypeError("provider must satisfy WeatherProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Weather provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def list_observations(
        self,
        *,
        station_reference: str | None = None,
        variable: WeatherVariable | str | None = None,
        observation_date: date | None = None,
        include_forecasts: bool = False,
    ) -> tuple[WeatherObservation, ...]:
        var = WeatherVariable(str(variable)) if variable is not None else None
        with self._lock:
            return tuple(
                o
                for o in self._observations
                if (station_reference is None or o.station_reference == station_reference)
                and (var is None or o.variable is var)
                and (observation_date is None or o.observation_date == observation_date)
                and (include_forecasts or not o.is_forecast)
            )
