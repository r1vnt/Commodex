"""External flow observation provider socket and registry (Section 17)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from threading import RLock
from typing import Protocol, runtime_checkable

from .types import FlowCommodityKind, FlowMeasurementType, FlowObservation

__all__ = (
    "BaseFlowObservable",
    "FlowProviderProtocol",
    "FlowObservationRegistry",
)


class BaseFlowObservable(ABC):
    """Abstract base interface for physical flow observables."""

    @property
    @abstractmethod
    def commodity_kind(self) -> FlowCommodityKind:
        """Commodity stream represented by this flow observable."""

    @property
    @abstractmethod
    def measurement_type(self) -> FlowMeasurementType:
        """Dimensional measurement type (rate vs interval quantity vs nomination/allocation/imbalance)."""


@runtime_checkable
class FlowProviderProtocol(Protocol):
    """Pluggable external provider socket supplying physical flow observations."""

    @property
    def provider_id(self) -> str: ...

    def get_flows(
        self,
        facility_id: str,
        *,
        gas_day: date | None = None,
        measurement_type: FlowMeasurementType | str | None = None,
    ) -> tuple[FlowObservation, ...]: ...


class FlowObservationRegistry:
    """Thread-safe registry for physical flow rates, interval quantities, nominations, and allocations."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._observations: list[FlowObservation] = []
        self._providers: list[FlowProviderProtocol] = []

    def add(self, obs: FlowObservation) -> None:
        if not isinstance(obs, FlowObservation):
            raise TypeError("obs must be a FlowObservation")
        with self._lock:
            self._observations.append(obs)

    def register_provider(self, provider: FlowProviderProtocol) -> None:
        if not isinstance(provider, FlowProviderProtocol):
            raise TypeError("provider must satisfy FlowProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Flow provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def list_flows(
        self,
        *,
        facility_id: str | None = None,
        commodity_kind: FlowCommodityKind | str | None = None,
        measurement_type: FlowMeasurementType | str | None = None,
        gas_day: date | None = None,
    ) -> tuple[FlowObservation, ...]:
        ck = FlowCommodityKind(str(commodity_kind).strip().lower()) if commodity_kind is not None else None
        mt = FlowMeasurementType(str(measurement_type).strip().lower()) if measurement_type is not None else None
        with self._lock:
            return tuple(
                o
                for o in self._observations
                if (facility_id is None or o.facility_id == facility_id)
                and (ck is None or o.commodity_kind is ck)
                and (mt is None or o.measurement_type is mt)
                and (gas_day is None or o.gas_day == gas_day)
            )
