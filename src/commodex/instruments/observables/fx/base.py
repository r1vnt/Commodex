"""External FX observation provider interface and registry socket (Section 13)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from threading import RLock
from typing import Protocol, runtime_checkable

from ....core.calendar.types import UTCTimestamp
from .currency_pair import CurrencyPair, parse_currency_pair
from .types import FXObservation, FXRateType

__all__ = (
    "BaseFXObservable",
    "FXProviderProtocol",
    "FXObservationRegistry",
)


def _utc(ts: datetime | UTCTimestamp) -> datetime:
    if isinstance(ts, UTCTimestamp):
        return ts.value
    if isinstance(ts, datetime):
        return UTCTimestamp(ts).value
    raise TypeError("as_of must be a timezone-aware datetime or UTCTimestamp")


class BaseFXObservable(ABC):
    """Abstract base interface for FX observables."""

    @property
    @abstractmethod
    def pair(self) -> CurrencyPair:
        """Directed currency pair ``base/quote``."""

    @abstractmethod
    def get_observation(self, *, as_of: datetime) -> FXObservation | None:
        """Return the latest FX observation known on or before ``as_of``."""


@runtime_checkable
class FXProviderProtocol(Protocol):
    """Pluggable external FX observation provider socket."""

    @property
    def provider_id(self) -> str: ...

    def get_fx(
        self,
        pair: CurrencyPair | str,
        *,
        as_of: datetime,
        rate_type: FXRateType | str | None = None,
        tenor: str | None = None,
    ) -> FXObservation | None: ...


class FXObservationRegistry:
    """Thread-safe point-in-time registry for externally supplied FX observations."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._observations: list[FXObservation] = []
        self._providers: list[FXProviderProtocol] = []

    def add(self, observation: FXObservation) -> None:
        if not isinstance(observation, FXObservation):
            raise TypeError("observation must be an FXObservation (never a ContractualFXRate)")
        with self._lock:
            self._observations.append(observation)

    def register_provider(self, provider: FXProviderProtocol) -> None:
        if not isinstance(provider, FXProviderProtocol):
            raise TypeError("provider must satisfy FXProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"FX provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def get_as_of(
        self,
        pair: CurrencyPair | str,
        *,
        as_of: datetime | UTCTimestamp,
        rate_type: FXRateType | str | None = None,
        tenor: str | None = None,
    ) -> FXObservation | None:
        """Return the latest matching :class:`FXObservation` with ``reference_timestamp <= as_of`` (no look-ahead)."""
        target = parse_currency_pair(pair)
        as_of_utc = _utc(as_of)
        target_rt = FXRateType(str(rate_type).strip().lower()) if rate_type is not None else None
        target_tenor = tenor.strip().upper() if tenor is not None else None

        with self._lock:
            matches = [
                obs
                for obs in self._observations
                if obs.pair == target
                and obs.reference_timestamp <= as_of_utc
                and (obs.valid_until is None or as_of_utc <= obs.valid_until)
                and (target_rt is None or obs.rate_type is target_rt)
                and (target_tenor is None or obs.tenor.upper() == target_tenor)
            ]
            providers = tuple(self._providers)

        if matches:
            matches.sort(key=lambda o: (o.reference_timestamp, o.revision))
            return matches[-1]

        for provider in providers:
            found = provider.get_fx(target, as_of=as_of_utc, rate_type=target_rt, tenor=tenor)
            if found is not None and found.reference_timestamp <= as_of_utc:
                return found
        return None
