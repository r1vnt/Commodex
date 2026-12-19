"""External quality & assay observation provider socket and registry (Section 18)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from threading import RLock
from typing import Protocol, runtime_checkable

from .enums import AssayStage, CommodityQualitySector
from .types import AssayRecord, QualityObservation

__all__ = (
    "BaseQualityObservable",
    "QualityProviderProtocol",
    "QualityObservationRegistry",
)


class BaseQualityObservable(ABC):
    """Abstract base interface for commodity quality observables."""

    @property
    @abstractmethod
    def attribute_reference(self) -> str:
        """Canonical quality attribute identifier."""

    @property
    @abstractmethod
    def commodity_sector(self) -> CommodityQualitySector | None:
        """Commodity sector to which this quality observable applies."""


@runtime_checkable
class QualityProviderProtocol(Protocol):
    """External laboratory, inspector, or assay provider socket."""

    @property
    def provider_id(self) -> str: ...

    def get_assay(self, assay_id: str) -> AssayRecord | None: ...


class QualityObservationRegistry:
    """Thread-safe registry for laboratory assays and individual quality measurements."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._observations: list[QualityObservation] = []
        self._assays: dict[str, AssayRecord] = {}
        self._providers: list[QualityProviderProtocol] = []

    def add_observation(self, obs: QualityObservation) -> None:
        if not isinstance(obs, QualityObservation):
            raise TypeError("obs must be a QualityObservation")
        with self._lock:
            self._observations.append(obs)

    def add_assay(self, assay: AssayRecord, *, overwrite: bool = False) -> None:
        if not isinstance(assay, AssayRecord):
            raise TypeError("assay must be an AssayRecord")
        with self._lock:
            if assay.assay_id in self._assays and not overwrite:
                raise ValueError(f"Assay {assay.assay_id!r} is already registered")
            self._assays[assay.assay_id] = assay

    def get_assay(self, assay_id: str) -> AssayRecord | None:
        aid = assay_id.strip()
        with self._lock:
            found = self._assays.get(aid)
            if found is not None:
                return found
            providers = tuple(self._providers)
        for p in providers:
            found = p.get_assay(aid)
            if found is not None:
                return found
        return None

    def register_provider(self, provider: QualityProviderProtocol) -> None:
        if not isinstance(provider, QualityProviderProtocol):
            raise TypeError("provider must satisfy QualityProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Quality provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def list_assays(
        self,
        *,
        lot_reference: str | None = None,
        assay_stage: AssayStage | str | None = None,
    ) -> tuple[AssayRecord, ...]:
        st = AssayStage(str(assay_stage).strip().lower()) if assay_stage is not None else None
        with self._lock:
            return tuple(
                a
                for a in self._assays.values()
                if (lot_reference is None or a.lot_reference == lot_reference)
                and (st is None or a.assay_stage is st)
            )
