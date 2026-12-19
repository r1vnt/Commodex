"""External volatility and correlation provider socket and registry (Section 14)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from threading import RLock
from typing import Protocol, runtime_checkable

from .enums import VolatilityModelConvention, VolatilityType
from .types import CorrelationObservation, VolatilityObservation

__all__ = (
    "BaseVolatilityObservable",
    "VolatilityProviderProtocol",
    "VolatilityObservationRegistry",
)


class BaseVolatilityObservable(ABC):
    """Abstract base interface for externally supplied volatility observables."""

    @property
    @abstractmethod
    def underlying_reference(self) -> str:
        """Underlying commodity or futures reference identifier."""

    @property
    @abstractmethod
    def model_convention(self) -> VolatilityModelConvention:
        """Dimensional volatility model convention (normal, lognormal, shifted lognormal)."""


@runtime_checkable
class VolatilityProviderProtocol(Protocol):
    """Pluggable external provider socket supplying volatility and correlation observations."""

    @property
    def provider_id(self) -> str: ...

    def get_volatility(
        self,
        underlying_reference: str,
        *,
        reference_date: date,
        expiry: date | str | None = None,
        volatility_type: VolatilityType | str | None = None,
    ) -> VolatilityObservation | None: ...


class VolatilityObservationRegistry:
    """Thread-safe registry for externally supplied volatility and correlation points."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._volatilities: list[VolatilityObservation] = []
        self._correlations: list[CorrelationObservation] = []
        self._providers: list[VolatilityProviderProtocol] = []

    def add_volatility(self, obs: VolatilityObservation) -> None:
        if not isinstance(obs, VolatilityObservation):
            raise TypeError("obs must be a VolatilityObservation")
        with self._lock:
            self._volatilities.append(obs)

    def add_correlation(self, obs: CorrelationObservation) -> None:
        if not isinstance(obs, CorrelationObservation):
            raise TypeError("obs must be a CorrelationObservation")
        with self._lock:
            self._correlations.append(obs)

    def register_provider(self, provider: VolatilityProviderProtocol) -> None:
        if not isinstance(provider, VolatilityProviderProtocol):
            raise TypeError("provider must satisfy VolatilityProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Volatility provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def list_volatilities(
        self,
        *,
        underlying_reference: str | None = None,
        reference_date: date | None = None,
        model_convention: VolatilityModelConvention | str | None = None,
    ) -> tuple[VolatilityObservation, ...]:
        mc = VolatilityModelConvention(str(model_convention).strip().lower()) if model_convention is not None else None
        with self._lock:
            items = [
                v
                for v in self._volatilities
                if (underlying_reference is None or v.underlying_reference == underlying_reference)
                and (reference_date is None or v.reference_date == reference_date)
                and (mc is None or v.model_convention is mc)
            ]
        return tuple(items)

    def get_correlation(
        self,
        observable_a: str,
        observable_b: str,
        *,
        reference_date: date,
    ) -> CorrelationObservation | None:
        pair = {observable_a.strip(), observable_b.strip()}
        with self._lock:
            matches = [
                c
                for c in self._correlations
                if {c.observable_a, c.observable_b} == pair and c.reference_date == reference_date
            ]
        return matches[-1] if matches else None
